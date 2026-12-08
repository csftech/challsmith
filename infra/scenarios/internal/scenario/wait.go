package scenario

import (
	"context"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"net/url"
	"path/filepath"
	"time"
)

const (
	// DefaultWait is used when the settings file is missing or unusable.
	DefaultWait = 30 * time.Second

	waitFileName    = "wait-timeout"
	maxWaitSeconds  = 120
	maxWaitDigits   = 3
	inspectTimeout  = 5 * time.Second
	healthHealthy   = "healthy"
	healthUnhealthy = "unhealthy"
	healthStarting  = "starting"
)

// dockerSocket is a variable so tests can point it at a socket in a temporary directory.
var dockerSocket = "/var/run/docker.sock"

// ReadWait reads how long to wait for healthy containers. The backend applies the same rule when it
// shows the setting: 1 to 3 ASCII digits, at most 120. Anything else gives DefaultWait.
func ReadWait(dir string) time.Duration {
	text, err := readTrimmed(filepath.Join(dir, waitFileName))
	if err != nil || text == "" || len(text) > maxWaitDigits {
		return DefaultWait
	}
	seconds := 0
	for _, char := range text {
		if char < '0' || char > '9' {
			return DefaultWait
		}
		seconds = seconds*10 + int(char-'0')
	}
	if seconds > maxWaitSeconds {
		return DefaultWait
	}
	return time.Duration(seconds) * time.Second
}

// ContainerState is what the wait needs to know about a container.
type ContainerState struct {
	Running bool
	Health  string // "" when the image has no HEALTHCHECK
}

// Inspector reads the state of the container with the given id.
type Inspector func(id string) (ContainerState, error)

// Target is a container to wait for, named as the author knows it.
type Target struct{ Name, ID string }

// WaitHealthy waits for each container with a HEALTHCHECK to become healthy, all within one limit.
// It returns one line per container that was not healthy when the wait ended.
func WaitHealthy(targets []Target, limit, tick time.Duration, inspect Inspector) []string {
	if limit <= 0 {
		return nil
	}
	deadline := time.Now().Add(limit)

	var notes []string
	for _, target := range targets {
		if reason := waitOne(target.ID, limit, deadline, tick, inspect); reason != "" {
			notes = append(notes, target.Name+": "+reason)
		}
	}
	return notes
}

// waitOne returns why the container is not healthy, or "" when it is healthy or has nothing to wait for.
func waitOne(id string, limit time.Duration, deadline time.Time, tick time.Duration, inspect Inspector) string {
	for {
		state, err := inspect(id)
		switch {
		case err != nil:
			return "cannot check health: " + err.Error()
		case !state.Running:
			return "stopped before it was healthy"
		case state.Health == "" || state.Health == healthHealthy:
			return ""
		case state.Health == healthUnhealthy:
			return "unhealthy"
		case state.Health != healthStarting:
			return "unexpected health status " + state.Health
		}

		remaining := time.Until(deadline)
		if remaining <= 0 {
			return fmt.Sprintf("not healthy after %s", limit)
		}
		time.Sleep(min(tick, remaining))
	}
}

// InspectDocker asks the Docker daemon, through its socket, for the state of a container.
func InspectDocker(id string) (ContainerState, error) {
	client := &http.Client{
		Timeout: inspectTimeout,
		Transport: &http.Transport{
			DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				var dialer net.Dialer
				return dialer.DialContext(ctx, "unix", dockerSocket)
			},
		},
	}
	defer client.CloseIdleConnections()

	resp, err := client.Get("http://docker/containers/" + url.PathEscape(id) + "/json")
	if err != nil {
		return ContainerState{}, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return ContainerState{}, fmt.Errorf("docker answered %s", resp.Status)
	}

	var body struct {
		State struct {
			Running bool
			Health  *struct{ Status string }
		}
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		return ContainerState{}, err
	}
	state := ContainerState{Running: body.State.Running}
	if body.State.Health != nil {
		state.Health = body.State.Health.Status
	}
	return state, nil
}
