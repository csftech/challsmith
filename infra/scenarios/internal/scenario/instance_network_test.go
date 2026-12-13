package scenario

import (
	"strings"
	"testing"

	"github.com/stretchr/testify/assert"
)

func TestBridgeName(t *testing.T) {
	assert.Equal(t, "chal-9f9f5111f7", BridgeName("0123456789abcdef"))
	assert.Equal(t, "chal-3465f6e697", BridgeName("fedcba9876543210"))
	assert.Len(t, BridgeName(strings.Repeat("x", 200)), 15)
}
