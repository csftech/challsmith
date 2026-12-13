package main

import (
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	sdk "github.com/ctfer-io/chall-manager/sdk"
	"github.com/pulumi/pulumi/sdk/v3/go/common/resource"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"

	"github.com/csftech/challsmith/infra/scenarios/internal/scenario"
)

const identity = "0123456789abcdef"

// TestMain points the scenario at an empty directory, so no test reads the real /etc path.
func TestMain(m *testing.M) {
	dir, err := os.MkdirTemp("", "challsmith-net")
	if err != nil {
		panic(err)
	}
	networkDir = dir
	// no test reaches a real Docker socket unless it installs its own inspector
	inspectContainer = func(string) (scenario.ContainerState, error) { return scenario.ContainerState{Running: true}, nil }
	code := m.Run()
	os.RemoveAll(dir)
	os.Exit(code)
}

// useNetwork gives the test a network directory holding the given files.
func useNetwork(t *testing.T, files map[string]string) {
	t.Helper()
	dir := t.TempDir()
	for name, content := range files {
		require.NoError(t, os.WriteFile(filepath.Join(dir, name), []byte(content), 0o644))
	}
	previous := networkDir
	networkDir = dir
	t.Cleanup(func() { networkDir = previous })
}

// inspected records which containers were checked and answers from a script per id.
type inspected struct {
	mu     sync.Mutex
	states map[string][]scenario.ContainerState // per container id; the last one repeats
	calls  map[string]int
}

func (i *inspected) inspect(id string) (scenario.ContainerState, error) {
	i.mu.Lock()
	defer i.mu.Unlock()
	n := i.calls[id]
	i.calls[id]++
	states := i.states[id]
	if len(states) == 0 {
		return scenario.ContainerState{Running: true}, nil
	}
	return states[min(n, len(states)-1)], nil
}

// useInspector replaces the Docker check for one test.
func useInspector(t *testing.T, states map[string][]scenario.ContainerState) *inspected {
	t.Helper()
	i := &inspected{states: states, calls: map[string]int{}}
	previous, previousTick := inspectContainer, pollInterval
	inspectContainer, pollInterval = i.inspect, time.Millisecond
	t.Cleanup(func() { inspectContainer, pollInterval = previous, previousTick })
	return i
}

type mocks struct {
	mu   sync.Mutex
	recs []rec
}
type rec struct {
	typ                 string
	name                string
	in                  resource.PropertyMap
	deleteBeforeReplace bool
}

func (m *mocks) NewResource(a pulumi.MockResourceArgs) (string, resource.PropertyMap, error) {
	m.mu.Lock()
	r := rec{typ: a.TypeToken, name: a.Name, in: a.Inputs}
	if a.RegisterRPC != nil {
		r.deleteBeforeReplace = a.RegisterRPC.GetDeleteBeforeReplace()
	}
	m.recs = append(m.recs, r)
	m.mu.Unlock()
	out := a.Inputs.Copy()
	if a.TypeToken == "docker:index/container:Container" {
		out["ports"] = resource.NewArrayProperty([]resource.PropertyValue{
			resource.NewObjectProperty(resource.PropertyMap{
				"internal": resource.NewNumberProperty(80),
				"ip":       resource.NewStringProperty("127.0.0.1"),
				"external": resource.NewNumberProperty(32768),
			}),
		})
	}
	return a.Name + "_id", out, nil
}
func (m *mocks) Call(pulumi.MockCallArgs) (resource.PropertyMap, error) { return nil, nil }

func run(t *testing.T, add map[string]string) (*mocks, string, []string, error) {
	m := &mocks{}
	var conn string
	var flags []string
	err := pulumi.RunErr(func(ctx *pulumi.Context) error {
		resp := &sdk.Response{}
		if err := deploy(&sdk.Request{Ctx: ctx, Config: &sdk.Configuration{Identity: identity, Additional: add}}, resp); err != nil {
			return err
		}
		// exported so RunErr waits for the applies before returning
		ctx.Export("conn", resp.ConnectionInfo.ApplyT(func(s string) string { conn = s; return s }))
		ctx.Export("flags", resp.Flags.ApplyT(func(s []string) []string { flags = s; return s }))
		return nil
	}, pulumi.WithMocks("project", "stack", m))
	return m, conn, flags, err
}

func base() map[string]string {
	return map[string]string{"image": "localhost:5000/x:1", "flag": "secret"}
}

func ofType(m *mocks, typ string) []rec {
	var out []rec
	for _, r := range m.recs {
		if r.typ == typ {
			out = append(out, r)
		}
	}
	return out
}

func containers(m *mocks) []rec { return ofType(m, "docker:index/container:Container") }

func networks(m *mocks) []rec { return ofType(m, "docker:index/network:Network") }

func dnsOf(r rec) []string {
	var out []string
	for _, e := range r.in["dns"].ArrayValue() {
		out = append(out, e.StringValue())
	}
	return out
}

func dnsOptsOf(r rec) []string {
	var out []string
	for _, e := range r.in["dnsOpts"].ArrayValue() {
		out = append(out, e.StringValue())
	}
	return out
}

func TestSingleOwnNetwork(t *testing.T) {
	m, _, _, err := run(t, base())
	require.NoError(t, err)
	nets := networks(m)
	require.Len(t, nets, 1)
	assert.Equal(t, "challenge-"+identity, nets[0].in["name"].StringValue())
	assert.Equal(t, "chal-9f9f5111f7", nets[0].in["options"].ObjectValue()["com.docker.network.bridge.name"].StringValue())
	assert.True(t, nets[0].deleteBeforeReplace)
	c := containers(m)[0]
	attached := c.in["networksAdvanced"].ArrayValue()
	require.Len(t, attached, 1)
	assert.Equal(t, "challenge-"+identity, attached[0].ObjectValue()["name"].StringValue())
	assert.True(t, c.deleteBeforeReplace)
	assert.Equal(t, []string{"127.0.0.1"}, dnsOf(c))
	assert.Equal(t, []string{"timeout:1", "attempts:1"}, dnsOptsOf(c))
}

func TestSingleCreatesLockedDownContainer(t *testing.T) {
	m, _, _, err := run(t, base())
	require.NoError(t, err)
	cs := containers(m)
	require.Len(t, cs, 1)
	in := cs[0].in
	port := in["ports"].ArrayValue()[0].ObjectValue()
	assert.Equal(t, "0.0.0.0", port["ip"].StringValue())
	assert.Equal(t, 80.0, port["internal"].NumberValue())
	found := false
	for _, e := range in["envs"].ArrayValue() {
		found = found || strings.HasPrefix(e.StringValue(), "FLAG=CTF{")
	}
	assert.True(t, found)
	assert.Equal(t, 256.0, in["memory"].NumberValue())
	assert.Equal(t, "0.5", in["cpus"].StringValue())
	assert.Equal(t, "no", in["restart"].StringValue())
	assert.Equal(t, "challenge-"+identity, in["name"].StringValue())
	// the image tag, not the id in the state: a republish re-tags the image and Docker collects the old id
	image := in["image"]
	require.True(t, image.IsString(), "the container must start from the image tag")
	assert.Equal(t, "localhost:5000/x:1", image.StringValue())
}

func TestSingleOutputsFlagAndConnectionInfo(t *testing.T) {
	useNetwork(t, map[string]string{"host-ip": "192.168.56.20"})
	_, conn, flags, err := run(t, base())
	require.NoError(t, err)
	cfg, _ := scenario.ParseSingle(base())
	want := scenario.BuildFlag(identity, cfg.Common)
	require.Equal(t, []string{want}, flags)
	assert.Contains(t, scenario.ContainerEnv(nil, want), "FLAG="+want)
	assert.Equal(t, "http://192.168.56.20:32768", conn)
}

func TestSingleTCP(t *testing.T) {
	useNetwork(t, map[string]string{"host-ip": "192.168.56.20"})
	a := base()
	a["protocol"] = "tcp"
	_, conn, _, err := run(t, a)
	require.NoError(t, err)
	assert.Equal(t, "nc 192.168.56.20 32768", conn)
}

func TestSingleInvalidConfigFails(t *testing.T) {
	m, _, _, err := run(t, map[string]string{"image": "x"})
	require.Error(t, err)
	assert.Empty(t, m.recs)
}

func TestSingleBlanksProxyEnv(t *testing.T) {
	m, _, flags, err := run(t, base())
	require.NoError(t, err)
	var got []string
	for _, e := range containers(m)[0].in["envs"].ArrayValue() {
		got = append(got, e.StringValue())
	}
	assert.Equal(t, scenario.ContainerEnv(nil, flags[0]), got)
	for _, k := range []string{"HTTP_PROXY=", "HTTPS_PROXY=", "ALL_PROXY=", "http_proxy=", "https_proxy=", "all_proxy=", "NO_PROXY=*", "no_proxy=*"} {
		assert.Contains(t, got, k)
	}
}

func TestSingleListenLoopback(t *testing.T) {
	useNetwork(t, map[string]string{"listen": "127.0.0.1"})
	m, conn, _, err := run(t, base())
	require.NoError(t, err)
	port := containers(m)[0].in["ports"].ArrayValue()[0].ObjectValue()
	assert.Equal(t, "127.0.0.1", port["ip"].StringValue())
	assert.Equal(t, "http://localhost:32768", conn)
}

func TestSingleBadListenFails(t *testing.T) {
	useNetwork(t, map[string]string{"listen": "::1"})
	m, _, _, err := run(t, base())
	require.Error(t, err)
	assert.Contains(t, err.Error(), "listen")
	assert.Empty(t, m.recs)
}

func TestSingleWaitsForHealthy(t *testing.T) {
	i := useInspector(t, map[string][]scenario.ContainerState{
		"container_id": {{Running: true, Health: "starting"}, {Running: true, Health: "healthy"}},
	})
	m, conn, _, err := run(t, base())
	require.NoError(t, err)
	assert.Equal(t, 2, i.calls["container_id"])
	assert.Equal(t, "http://VM-IP:32768", conn)
	for _, c := range containers(m) {
		assert.NotContains(t, c.in, resource.PropertyKey("wait"))
		assert.NotContains(t, c.in, resource.PropertyKey("waitTimeout"))
	}
}
