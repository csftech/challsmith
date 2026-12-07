package scenario

import (
	"testing"

	"github.com/stretchr/testify/assert"
)

func TestConnectionInfo(t *testing.T) {
	assert.Equal(t, "http://192.168.56.20:32768", ConnectionInfo("http", "192.168.56.20", 32768))
	assert.Equal(t, "nc 192.168.56.20 32768", ConnectionInfo("tcp", "192.168.56.20", 32768))
	assert.Equal(t, "http://localhost:32768", ConnectionInfo("http", "localhost", 32768))
}
