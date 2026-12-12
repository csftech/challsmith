package main

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"slices"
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
	typ  string
	name string
	in   resource.PropertyMap
	deps []string
	// from the registration request: what makes a changed input a replacement, and the replace order
	replaceOnChanges    []string
	deleteBeforeReplace bool
}

func (m *mocks) NewResource(a pulumi.MockResourceArgs) (string, resource.PropertyMap, error) {
	m.mu.Lock()
	r := rec{typ: a.TypeToken, name: a.Name, in: a.Inputs}
	if a.RegisterRPC != nil {
		r.deps = a.RegisterRPC.GetDependencies()
		r.replaceOnChanges = a.RegisterRPC.GetReplaceOnChanges()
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

const svcs = `[{"name":"web","image":"w:1","port":80,"entry":true},{"name":"php","image":"p:1","env":{"A":"b"}},{"name":"db","image":"d:1","env":{"MYSQL_PASSWORD":"pw"}}]`

func base() map[string]string {
	return map[string]string{"flag": "secret", "services": svcs}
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

func envs(r rec) []string {
	var out []string
	for _, e := range r.in["envs"].ArrayValue() {
		out = append(out, e.StringValue())
	}
	return out
}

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

func TestMultiOneNetworkAllAttached(t *testing.T) {
	m, _, _, err := run(t, base())
	require.NoError(t, err)
	nets := ofType(m, "docker:index/network:Network")
	require.Len(t, nets, 1)
	assert.Equal(t, "challenge-"+identity, nets[0].in["name"].StringValue())
	assert.False(t, nets[0].in["internal"].BoolValue())
	assert.Equal(t, "chal-9f9f5111f7", nets[0].in["options"].ObjectValue()["com.docker.network.bridge.name"].StringValue())
	assert.True(t, nets[0].deleteBeforeReplace)
	cs := containers(m)
	require.Len(t, cs, 3)
	for _, c := range cs {
		assert.True(t, c.deleteBeforeReplace, c.name)
		assert.Equal(t, []string{"127.0.0.1"}, dnsOf(c), c.name)
		assert.Equal(t, []string{"timeout:1", "attempts:1"}, dnsOptsOf(c), c.name)
	}
	for _, c := range cs {
		na := c.in["networksAdvanced"].ArrayValue()
		require.Len(t, na, 1)
		o := na[0].ObjectValue()
		assert.Equal(t, "challenge-"+identity, o["name"].StringValue())
		name := strings.TrimPrefix(c.in["name"].StringValue(), "challenge-"+identity+"-")
		require.Len(t, o["aliases"].ArrayValue(), 1)
		assert.Equal(t, name, o["aliases"].ArrayValue()[0].StringValue())
		assert.Equal(t, 256.0, c.in["memory"].NumberValue())
		assert.Equal(t, "0.5", c.in["cpus"].StringValue())
		assert.Equal(t, "no", c.in["restart"].StringValue())
	}
}

func TestMultiOnlyEntryPublishes(t *testing.T) {
	m, _, _, err := run(t, base())
	require.NoError(t, err)
	for _, c := range containers(m) {
		var ports []resource.PropertyValue
		if c.in["ports"].IsArray() {
			ports = c.in["ports"].ArrayValue()
		}
		if c.in["name"].StringValue() == "challenge-"+identity+"-web" {
			require.Len(t, ports, 1)
			assert.Equal(t, "0.0.0.0", ports[0].ObjectValue()["ip"].StringValue())
			assert.Equal(t, 80.0, ports[0].ObjectValue()["internal"].NumberValue())
		} else {
			assert.Empty(t, ports)
		}
	}
}

func TestMultiFlagInAllContainers(t *testing.T) {
	m, _, flags, err := run(t, base())
	require.NoError(t, err)
	require.Len(t, flags, 1)
	for _, c := range containers(m) {
		assert.Contains(t, envs(c), "FLAG="+flags[0])
	}
	for _, c := range containers(m) {
		if strings.HasSuffix(c.in["name"].StringValue(), "-db") {
			assert.Contains(t, envs(c), "MYSQL_PASSWORD=pw")
		}
	}
}

func TestMultiServiceEnvCannotOverrideFlag(t *testing.T) {
	a := base()
	a["services"] = `[{"name":"web","image":"w:1","port":80,"entry":true,"env":{"FLAG":"x"}}]`
	m, _, flags, err := run(t, a)
	require.NoError(t, err)
	e := envs(containers(m)[0])
	assert.Equal(t, scenario.ContainerEnv(nil, flags[0]), e)
}

func TestMultiOutputs(t *testing.T) {
	useNetwork(t, map[string]string{"host-ip": "192.168.56.20"})
	_, conn, flags, err := run(t, base())
	require.NoError(t, err)
	assert.Equal(t, "http://192.168.56.20:32768", conn)
	cfg, _ := scenario.ParseMulti(base())
	assert.Equal(t, []string{scenario.BuildFlag(identity, cfg.Common)}, flags)
}

func TestMultiInvalidConfigFails(t *testing.T) {
	m, _, _, err := run(t, map[string]string{"flag": "x"})
	require.Error(t, err)
	assert.Empty(t, m.recs)
}

func TestMultiServiceEnvCannotSetProxy(t *testing.T) {
	a := base()
	a["services"] = `[{"name":"web","image":"w:1","port":80,"entry":true,"env":{"HTTP_PROXY":"http://x:1","http_proxy":"http://x:1"}}]`
	m, _, _, err := run(t, a)
	require.NoError(t, err)
	e := envs(containers(m)[0])
	assert.Contains(t, e, "HTTP_PROXY=")
	assert.Contains(t, e, "http_proxy=")
	for _, k := range []string{"HTTPS_PROXY=", "ALL_PROXY=", "https_proxy=", "all_proxy=", "NO_PROXY=*", "no_proxy=*"} {
		assert.Contains(t, e, k)
	}
	assert.NotContains(t, e, "HTTP_PROXY=http://x:1")
}

// web mounts php:/app and is listed before php, like the nginx-php-db template; cache mounts the same path.
func withMounts(phpImage string) map[string]string {
	a := base()
	a["services"] = `[{"name":"web","image":"w:1","port":80,"entry":true,"mount":{"from":"php","path":"/app"}},` +
		`{"name":"php","image":"` + phpImage + `"},{"name":"db","image":"d:1"},` +
		`{"name":"cache","image":"c:1","mount":{"from":"php","path":"/app"}}]`
	return a
}

func volumes(m *mocks) []rec { return ofType(m, "docker:index/volume:Volume") }

func container(m *mocks, svc string) rec {
	for _, c := range containers(m) {
		if c.name == "container-"+svc {
			return c
		}
	}
	return rec{}
}

// imageInput is the container's image input as text, empty when it is not a plain string.
func imageInput(r rec) string {
	image := r.in["image"]
	if !image.IsString() {
		return ""
	}
	return image.StringValue()
}

func dependsOn(r rec, name string) bool {
	return slices.ContainsFunc(r.deps, func(urn string) bool { return strings.HasSuffix(urn, "::"+name) })
}

// web mounts php:/app read-only, db mounts the same path read-write.
func TestMultiMountReadWrite(t *testing.T) {
	a := base()
	a["services"] = `[{"name":"web","image":"w:1","port":80,"entry":true,"mount":{"from":"php","path":"/app"}},` +
		`{"name":"php","image":"p:1"},` +
		`{"name":"db","image":"d:1","mount":{"from":"php","path":"/app","rw":true}}]`
	m, _, _, err := run(t, a)
	require.NoError(t, err)
	vols := volumes(m)
	require.Len(t, vols, 1)
	volumeName := vols[0].in["name"].StringValue()

	mountOf := func(svc string) resource.PropertyMap {
		c := container(m, svc)
		require.True(t, c.in["mounts"].IsArray(), svc)
		ms := c.in["mounts"].ArrayValue()
		require.Len(t, ms, 1, svc)
		return ms[0].ObjectValue()
	}
	web := mountOf("web")
	require.True(t, web["readOnly"].IsBool())
	assert.True(t, web["readOnly"].BoolValue())
	db := mountOf("db")
	require.True(t, db["readOnly"].IsBool())
	assert.False(t, db["readOnly"].BoolValue())
	assert.Equal(t, volumeName, db["source"].StringValue())
	assert.True(t, db["volumeOptions"].ObjectValue()["noCopy"].BoolValue())
	assert.True(t, dependsOn(container(m, "db"), "container-php"))
}

func TestMultiMountSharesOneVolume(t *testing.T) {
	m, _, _, err := run(t, withMounts("p:1"))
	require.NoError(t, err)
	vols := volumes(m)
	require.Len(t, vols, 1)
	sum := sha256.Sum256([]byte("p:1\n/app"))
	h := hex.EncodeToString(sum[:])[:12]
	assert.Equal(t, "volume-php-"+h, vols[0].name)
	name := "challenge-" + identity + "-php-" + h
	assert.Equal(t, name, vols[0].in["name"].StringValue())
	require.Len(t, containers(m), 4)
	isTrue := func(v resource.PropertyValue) bool { return v.IsBool() && v.BoolValue() }
	// only the source writes, and only its image fills the volume
	php := container(m, "php")
	require.True(t, php.in["volumes"].IsArray())
	vs := php.in["volumes"].ArrayValue()
	require.Len(t, vs, 1)
	v := vs[0].ObjectValue()
	assert.Equal(t, name, v["volumeName"].StringValue())
	assert.Equal(t, "/app", v["containerPath"].StringValue())
	assert.False(t, isTrue(v["readOnly"]))
	assert.False(t, php.in.HasValue("mounts"))
	assert.True(t, dependsOn(php, vols[0].name))
	for _, svc := range []string{"web", "cache"} {
		c := container(m, svc)
		assert.False(t, c.in.HasValue("volumes"), svc)
		require.True(t, c.in["mounts"].IsArray(), svc)
		ms := c.in["mounts"].ArrayValue()
		require.Len(t, ms, 1, svc)
		mt := ms[0].ObjectValue()
		assert.Equal(t, "volume", mt["type"].StringValue(), svc)
		assert.Equal(t, name, mt["source"].StringValue(), svc)
		assert.Equal(t, "/app", mt["target"].StringValue(), svc)
		assert.True(t, isTrue(mt["readOnly"]), svc)
		require.True(t, mt["volumeOptions"].IsObject(), svc)
		assert.True(t, isTrue(mt["volumeOptions"].ObjectValue()["noCopy"]), svc)
		assert.True(t, dependsOn(c, vols[0].name), svc)
		assert.True(t, dependsOn(c, "container-php"), svc)
	}
	assert.False(t, container(m, "db").in.HasValue("volumes"))
	// Docker cannot change a container's mounts, so a new volume must re-create the containers using it
	for _, svc := range []string{"web", "cache", "php"} {
		c := container(m, svc)
		assert.Contains(t, c.replaceOnChanges, "mounts", svc)
		assert.Contains(t, c.replaceOnChanges, "volumes", svc)
		assert.True(t, c.deleteBeforeReplace, svc)
	}
	db := container(m, "db")
	assert.Empty(t, db.replaceOnChanges)
	assert.True(t, db.deleteBeforeReplace)
	// the image id in the state goes stale when Docker collects the old image, the tag does not
	tags := map[string]string{"web": "w:1", "cache": "c:1", "php": "p:1", "db": "d:1"}
	for svc, tag := range tags {
		assert.Equal(t, tag, imageInput(container(m, svc)), svc)
	}
}

func TestMultiVolumeFollowsSourceImage(t *testing.T) {
	name := func(phpImage string) string {
		m, _, _, err := run(t, withMounts(phpImage))
		require.NoError(t, err)
		vols := volumes(m)
		require.Len(t, vols, 1)
		return vols[0].in["name"].StringValue()
	}
	assert.NotEqual(t, name("p:1"), name("p:2"))
}

func TestMultiSourceVolumesSortedByPath(t *testing.T) {
	a := base()
	a["services"] = `[{"name":"web","image":"w:1","port":80,"entry":true,"mount":{"from":"php","path":"/srv"}},` +
		`{"name":"php","image":"p:1"},{"name":"cache","image":"c:1","mount":{"from":"php","path":"/app"}}]`
	m, _, _, err := run(t, a)
	require.NoError(t, err)
	assert.Len(t, volumes(m), 2)
	php := container(m, "php")
	require.True(t, php.in["volumes"].IsArray())
	var paths []string
	for _, v := range php.in["volumes"].ArrayValue() {
		paths = append(paths, v.ObjectValue()["containerPath"].StringValue())
	}
	assert.Equal(t, []string{"/app", "/srv"}, paths)
}

func TestMultiNoMountNoVolume(t *testing.T) {
	m, _, _, err := run(t, base())
	require.NoError(t, err)
	assert.Empty(t, volumes(m))
	tags := map[string]string{"container-web": "w:1", "container-php": "p:1", "container-db": "d:1"}
	for _, c := range containers(m) {
		assert.False(t, c.in.HasValue("volumes"), c.name)
		assert.False(t, c.in.HasValue("mounts"), c.name)
		assert.Empty(t, c.replaceOnChanges, c.name)
		assert.True(t, c.deleteBeforeReplace, c.name)
		// every container starts from its image tag, mount or not
		assert.Equal(t, tags[c.name], imageInput(c), c.name)
	}
}

func TestMultiTCPUsesVMIP(t *testing.T) {
	useNetwork(t, map[string]string{"host-ip": "192.168.56.20"})
	a := base()
	a["protocol"] = "tcp"
	_, conn, _, err := run(t, a)
	require.NoError(t, err)
	assert.Equal(t, "nc 192.168.56.20 32768", conn)
}

func TestMultiListenLoopback(t *testing.T) {
	useNetwork(t, map[string]string{"listen": "127.0.0.1"})
	m, conn, _, err := run(t, base())
	require.NoError(t, err)
	for _, c := range containers(m) {
		if c.in["name"].StringValue() != "challenge-"+identity+"-web" {
			assert.False(t, c.in["ports"].IsArray())
			continue
		}
		port := c.in["ports"].ArrayValue()[0].ObjectValue()
		assert.Equal(t, "127.0.0.1", port["ip"].StringValue())
	}
	assert.Equal(t, "http://localhost:32768", conn)
}

func TestMultiBadListenFails(t *testing.T) {
	useNetwork(t, map[string]string{"listen": "::1"})
	m, _, _, err := run(t, base())
	require.Error(t, err)
	assert.Contains(t, err.Error(), "listen")
	assert.Empty(t, m.recs)
}

func TestMultiWaitsForHealthy(t *testing.T) {
	i := useInspector(t, map[string][]scenario.ContainerState{
		"container-db_id": {{Running: true, Health: "starting"}, {Running: true, Health: "healthy"}},
	})
	m, conn, _, err := run(t, base())
	require.NoError(t, err)
	assert.Equal(t, "http://VM-IP:32768", conn)
	assert.Equal(t, 2, i.calls["container-db_id"])
	assert.Equal(t, 1, i.calls["container-web_id"])
	assert.Equal(t, 1, i.calls["container-php_id"])
	for _, c := range containers(m) {
		assert.NotContains(t, c.in, resource.PropertyKey("wait"))
		assert.NotContains(t, c.in, resource.PropertyKey("waitTimeout"))
	}
}

func TestMultiNoWaitWhenZero(t *testing.T) {
	useNetwork(t, map[string]string{"wait-timeout": "0\n"})
	i := useInspector(t, nil)
	_, conn, _, err := run(t, base())
	require.NoError(t, err)
	assert.Equal(t, "http://VM-IP:32768", conn)
	assert.Empty(t, i.calls)
}

func TestMultiLinkWhenNeverHealthy(t *testing.T) {
	useNetwork(t, map[string]string{"wait-timeout": "1\n"})
	useInspector(t, map[string][]scenario.ContainerState{
		"container-db_id": {{Running: true, Health: "starting"}},
	})
	_, conn, _, err := run(t, base())
	require.NoError(t, err)
	assert.Equal(t, "http://VM-IP:32768", conn)
}
