package scenario

import (
	"errors"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestReadWait(t *testing.T) {
	tests := []struct {
		name    string
		content *string
		want    time.Duration
	}{
		{"missing file", nil, 30 * time.Second},
		{"empty", ptr(""), 30 * time.Second},
		{"zero", ptr("0"), 0},
		{"max", ptr("120"), 120 * time.Second},
		{"surrounding whitespace", ptr(" 15\n"), 15 * time.Second},
		{"above max", ptr("121"), 30 * time.Second},
		{"negative", ptr("-1"), 30 * time.Second},
		{"plus sign", ptr("+5"), 30 * time.Second},
		{"letters", ptr("abc"), 30 * time.Second},
		{"decimal", ptr("1.5"), 30 * time.Second},
		{"zero padded past three digits", ptr("0090"), 30 * time.Second},
		{"non-ASCII digits", ptr("٣"), 30 * time.Second},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			files := map[string]string{}
			if tt.content != nil {
				files["wait-timeout"] = *tt.content
			}
			assert.Equal(t, tt.want, ReadWait(writeNetworkDir(t, files)))
		})
	}
}

func TestReadWaitUnreadableFile(t *testing.T) {
	dir := writeNetworkDir(t, nil)
	require.NoError(t, os.Mkdir(filepath.Join(dir, "wait-timeout"), 0o755))
	assert.Equal(t, DefaultWait, ReadWait(dir))
}

func ptr(s string) *string { return &s }

// script answers each inspect call with the next state, then keeps repeating the last one.
type script struct {
	states []ContainerState
	err    error
	calls  map[string]int
}

func (s *script) inspect(id string) (ContainerState, error) {
	if s.calls == nil {
		s.calls = map[string]int{}
	}
	n := s.calls[id]
	s.calls[id]++
	if s.err != nil {
		return ContainerState{}, s.err
	}
	return s.states[min(n, len(s.states)-1)], nil
}

func running(health string) ContainerState { return ContainerState{Running: true, Health: health} }

const (
	testLimit = 50 * time.Millisecond
	testTick  = 5 * time.Millisecond
)

func TestWaitHealthy(t *testing.T) {
	one := []Target{{Name: "db", ID: "db1"}}

	t.Run("limit zero never inspects", func(t *testing.T) {
		s := &script{states: []ContainerState{running("starting")}}
		assert.Nil(t, WaitHealthy(one, 0, testTick, s.inspect))
		assert.Empty(t, s.calls)
	})
	t.Run("starting then healthy", func(t *testing.T) {
		s := &script{states: []ContainerState{running("starting"), running("starting"), running("healthy")}}
		assert.Nil(t, WaitHealthy(one, testLimit, testTick, s.inspect))
		assert.Equal(t, 3, s.calls["db1"])
	})
	t.Run("no HEALTHCHECK ends at once", func(t *testing.T) {
		s := &script{states: []ContainerState{running("")}}
		assert.Nil(t, WaitHealthy(one, testLimit, testTick, s.inspect))
		assert.Equal(t, 1, s.calls["db1"])
	})
	t.Run("unhealthy", func(t *testing.T) {
		s := &script{states: []ContainerState{running("unhealthy")}}
		notes := WaitHealthy(one, testLimit, testTick, s.inspect)
		require.Len(t, notes, 1)
		assert.Equal(t, "db: unhealthy", notes[0])
		assert.Equal(t, 1, s.calls["db1"])
	})
	t.Run("stopped", func(t *testing.T) {
		s := &script{states: []ContainerState{{Running: false, Health: "starting"}}}
		notes := WaitHealthy(one, testLimit, testTick, s.inspect)
		require.Len(t, notes, 1)
		assert.Contains(t, notes[0], "stopped")
		assert.Equal(t, 1, s.calls["db1"])
	})
	t.Run("inspect error", func(t *testing.T) {
		s := &script{err: errors.New("socket gone")}
		notes := WaitHealthy(one, testLimit, testTick, s.inspect)
		require.Len(t, notes, 1)
		assert.Contains(t, notes[0], "socket gone")
		assert.Equal(t, 1, s.calls["db1"])
	})
	t.Run("always starting stops at the limit", func(t *testing.T) {
		s := &script{states: []ContainerState{running("starting")}}
		began := time.Now()
		notes := WaitHealthy(one, testLimit, testTick, s.inspect)
		elapsed := time.Since(began)
		require.Len(t, notes, 1)
		assert.Contains(t, notes[0], "not healthy after")
		// The deadline is absolute, so the wait never ends before the limit.
		assert.GreaterOrEqual(t, elapsed, testLimit)
		assert.LessOrEqual(t, elapsed, testLimit+100*time.Millisecond)
	})
	t.Run("an unknown health status ends the wait", func(t *testing.T) {
		s := &script{states: []ContainerState{running("weird")}}
		notes := WaitHealthy(one, testLimit, testTick, s.inspect)
		require.Len(t, notes, 1)
		assert.Equal(t, "db: unexpected health status weird", notes[0])
		assert.Equal(t, 1, s.calls["db1"])
	})
	t.Run("containers share one deadline", func(t *testing.T) {
		targets := []Target{{Name: "a", ID: "a1"}, {Name: "b", ID: "b1"}}
		s := &script{states: []ContainerState{running("starting")}}
		notes := WaitHealthy(targets, testLimit, testTick, s.inspect)
		require.Len(t, notes, 2)
		// The first container used up the limit, so the second is checked once and not waited for.
		assert.Equal(t, 1, s.calls["b1"])
		assert.Greater(t, s.calls["a1"], 1)
	})
	t.Run("a container without HEALTHCHECK is inspected once", func(t *testing.T) {
		targets := []Target{{Name: "web", ID: "web1"}, {Name: "db", ID: "db1"}}
		byID := map[string]*script{
			"web1": {states: []ContainerState{running("")}},
			"db1":  {states: []ContainerState{running("starting"), running("healthy")}},
		}
		inspect := func(id string) (ContainerState, error) { return byID[id].inspect(id) }
		assert.Nil(t, WaitHealthy(targets, testLimit, testTick, inspect))
		assert.Equal(t, 1, byID["web1"].calls["web1"])
		assert.Equal(t, 2, byID["db1"].calls["db1"])
	})
}

// serveDocker answers every request on a unix socket in a temporary directory and points InspectDocker at it.
func serveDocker(t *testing.T, handler http.HandlerFunc) {
	t.Helper()
	socket := filepath.Join(t.TempDir(), "docker.sock")
	listener, err := net.Listen("unix", socket)
	require.NoError(t, err)
	server := &http.Server{Handler: handler}
	go server.Serve(listener)
	t.Cleanup(func() { server.Close() })

	previous := dockerSocket
	dockerSocket = socket
	t.Cleanup(func() { dockerSocket = previous })
}

func TestInspectDocker(t *testing.T) {
	t.Run("with a health check", func(t *testing.T) {
		serveDocker(t, func(w http.ResponseWriter, r *http.Request) {
			assert.Equal(t, "/containers/abc/json", r.URL.Path)
			w.Write([]byte(`{"State":{"Running":true,"Health":{"Status":"starting"}}}`))
		})
		state, err := InspectDocker("abc")
		require.NoError(t, err)
		assert.Equal(t, ContainerState{Running: true, Health: "starting"}, state)
	})
	t.Run("without a health check", func(t *testing.T) {
		serveDocker(t, func(w http.ResponseWriter, r *http.Request) {
			w.Write([]byte(`{"State":{"Running":true}}`))
		})
		state, err := InspectDocker("abc")
		require.NoError(t, err)
		assert.Equal(t, ContainerState{Running: true}, state)
	})
	t.Run("unknown container", func(t *testing.T) {
		serveDocker(t, func(w http.ResponseWriter, r *http.Request) { http.NotFound(w, r) })
		_, err := InspectDocker("abc")
		assert.Error(t, err)
	})
}
