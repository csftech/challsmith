package scenario

import (
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestParseSingleDefaults(t *testing.T) {
	c, err := ParseSingle(map[string]string{"image": "localhost:5000/x:1", "flag": "abc"})
	require.NoError(t, err)
	assert.Equal(t, 80, c.Port)
	assert.Equal(t, "http", c.Protocol)
	assert.Equal(t, "CTF", c.FlagPrefix)
	assert.Equal(t, 256, c.MemoryMB)
	assert.Equal(t, 0.5, c.CPUs)
}

func TestParseSingleExplicitFlagPrefixWinsOverDefault(t *testing.T) {
	c, err := ParseSingle(map[string]string{"image": "localhost:5000/x:1", "flag": "abc", "flag_prefix": "APS"})
	require.NoError(t, err)
	assert.Equal(t, "APS", c.FlagPrefix)
	assert.Equal(t, "APS{abc_3f9a1c07e2b84d65}", BuildFlag("3f9a1c07e2b84d65", c.Common))
}

func TestParseSingleRequiresImageAndFlag(t *testing.T) {
	_, err := ParseSingle(map[string]string{"flag": "abc"})
	require.Error(t, err)
	assert.Contains(t, err.Error(), "image")
	_, err = ParseSingle(map[string]string{"image": "x"})
	require.Error(t, err)
	assert.Contains(t, err.Error(), "flag")
}

func TestParseSingleRejectsBadPort(t *testing.T) {
	for _, p := range []string{"abc", "0", "70000"} {
		_, err := ParseSingle(map[string]string{"image": "x", "flag": "f", "port": p})
		assert.Error(t, err, p)
	}
}

func TestParseSingleRejectsBadProtocol(t *testing.T) {
	_, err := ParseSingle(map[string]string{"image": "x", "flag": "f", "protocol": "udp"})
	assert.Error(t, err)
}

func TestParseMemory(t *testing.T) {
	for in, want := range map[string]int{"512m": 512, "1g": 1024} {
		c, err := ParseSingle(map[string]string{"image": "x", "flag": "f", "memory": in})
		require.NoError(t, err)
		assert.Equal(t, want, c.MemoryMB)
	}
	_, err := ParseSingle(map[string]string{"image": "x", "flag": "f", "memory": "abc"})
	assert.Error(t, err)
}

const goodServices = `[{"name":"web","image":"a","port":80,"entry":true},{"name":"db","image":"b","env":{"X":"1"}},{"name":"cache","image":"c"}]`

func multi(services string) map[string]string {
	return map[string]string{"flag": "f", "services": services}
}

func TestParseMultiEntry(t *testing.T) {
	c, err := ParseMulti(multi(goodServices))
	require.NoError(t, err)
	require.Len(t, c.Services, 3)
	assert.True(t, c.Services[0].Entry)
	assert.Equal(t, "web", c.Services[0].Name)
	assert.Equal(t, 80, c.Services[0].Port)
}

func TestParseMultiRejects(t *testing.T) {
	cases := map[string]string{
		"bad json":      `{`,
		"no entry":      `[{"name":"a","image":"x","port":80}]`,
		"two entries":   `[{"name":"a","image":"x","port":80,"entry":true},{"name":"b","image":"x","port":80,"entry":true}]`,
		"entry no port": `[{"name":"a","image":"x","entry":true}]`,
		"dup name":      `[{"name":"a","image":"x","port":80,"entry":true},{"name":"a","image":"x"}]`,
		"bad name":      `[{"name":"A_b","image":"x","port":80,"entry":true}]`,
	}
	for name, s := range cases {
		_, err := ParseMulti(multi(s))
		assert.Error(t, err, name)
	}
	_, err := ParseMulti(map[string]string{"services": goodServices})
	assert.Error(t, err)
	_, err = ParseMulti(map[string]string{"flag": "f"})
	assert.Error(t, err)
}

// web mounts <from>:<path>; php and db mount nothing.
func mountSvcs(from, path string) string {
	return `[{"name":"web","image":"a","port":80,"entry":true,"mount":{"from":"` + from + `","path":"` + path + `"}},{"name":"php","image":"p"},{"name":"db","image":"b"}]`
}

func TestParseMultiMount(t *testing.T) {
	c, err := ParseMulti(multi(mountSvcs("php", "/app")))
	require.NoError(t, err)
	require.Len(t, c.Services, 3)
	assert.Equal(t, &Mount{From: "php", Path: "/app"}, c.Services[0].Mount)
	assert.False(t, c.Services[0].Mount.RW)
	assert.Nil(t, c.Services[1].Mount)
	assert.Nil(t, c.Services[2].Mount)
	_, err = ParseMulti(multi(mountSvcs("php", "/app/.well-known")))
	assert.NoError(t, err, "dot-leading segments are legal")
}

func TestParseMultiMountRW(t *testing.T) {
	services := `[{"name":"web","image":"a","port":80,"entry":true,"mount":{"from":"php","path":"/app","rw":true}},{"name":"php","image":"p"}]`
	c, err := ParseMulti(multi(services))
	require.NoError(t, err)
	assert.Equal(t, &Mount{From: "php", Path: "/app", RW: true}, c.Services[0].Mount)
}

func TestParseMultiWait(t *testing.T) {
	services := `[{"name":"web","image":"a","port":80,"entry":true},{"name":"db","image":"d","wait":true}]`
	c, err := ParseMulti(multi(services))
	require.NoError(t, err)
	assert.False(t, c.Services[0].Wait)
	assert.True(t, c.Services[1].Wait)
}

func TestParseMultiRejectsMount(t *testing.T) {
	cases := map[string]string{
		"missing source": mountSvcs("nope", "/app"),
		"self":           mountSvcs("web", "/app"),
		"chain":          `[{"name":"web","image":"a","port":80,"entry":true,"mount":{"from":"php","path":"/app"}},{"name":"php","image":"p","mount":{"from":"db","path":"/data"}},{"name":"db","image":"b"}]`,
		"relative":       mountSvcs("php", "app"),
		"root":           mountSvcs("php", "/"),
		"dotdot segment": mountSvcs("php", "/a/../b"),
		"dot segment":    mountSvcs("php", "/a/./b"),
		"trailing slash": mountSvcs("php", "/app/"),
		"colon":          mountSvcs("php", "/a:b"),
		"dotdot inside":  mountSvcs("php", "/a..b"),
		"empty":          mountSvcs("php", ""),
	}
	for name, s := range cases {
		_, err := ParseMulti(multi(s))
		assert.ErrorContains(t, err, "mount", name)
	}
}
