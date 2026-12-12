package scenario

import (
	"testing"

	"github.com/stretchr/testify/assert"
)

func TestContainerEnvBlanksProxyAndSetsFlagLast(t *testing.T) {
	got := ContainerEnv(map[string]string{"HTTP_PROXY": "x", "FLAG": "evil", "A": "1"}, "real")
	assert.Equal(t, []string{
		"A=1", "ALL_PROXY=", "FLAG=real", "HTTPS_PROXY=", "HTTP_PROXY=", "NO_PROXY=*",
		"all_proxy=", "http_proxy=", "https_proxy=", "no_proxy=*",
	}, got)
}

func TestContainerEnvServiceCannotSetNoProxy(t *testing.T) {
	got := ContainerEnv(map[string]string{"NO_PROXY": "example.com", "no_proxy": "example.com"}, "real")
	assert.Contains(t, got, "NO_PROXY=*")
	assert.Contains(t, got, "no_proxy=*")
	assert.NotContains(t, got, "NO_PROXY=example.com")
	assert.NotContains(t, got, "no_proxy=example.com")
}
