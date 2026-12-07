package scenario

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func writeNetworkDir(t *testing.T, files map[string]string) string {
	t.Helper()
	dir := t.TempDir()
	for name, content := range files {
		require.NoError(t, os.WriteFile(filepath.Join(dir, name), []byte(content), 0o644))
	}
	return dir
}

func TestReadNetwork(t *testing.T) {
	tests := []struct {
		name  string
		files map[string]string
		want  Network
	}{
		{"no files", nil, Network{Listen: "0.0.0.0", Host: "VM-IP"}},
		{
			"blank listen with a VM IP",
			map[string]string{"listen": "\n", "host-ip": "192.168.56.20\n"},
			Network{Listen: "0.0.0.0", Host: "192.168.56.20"},
		},
		{
			"loopback",
			map[string]string{"listen": "127.0.0.1\n"},
			Network{Listen: "127.0.0.1", Host: "localhost"},
		},
		{
			"another loopback address is its own host",
			map[string]string{"listen": "127.1.2.3"},
			Network{Listen: "127.1.2.3", Host: "127.1.2.3"},
		},
		{
			"a specific address is its own host",
			map[string]string{"listen": " 192.168.56.20 ", "host-ip": "10.0.0.5"},
			Network{Listen: "192.168.56.20", Host: "192.168.56.20"},
		},
		{
			"garbage VM IP",
			map[string]string{"listen": "0.0.0.0", "host-ip": "not-an-ip"},
			Network{Listen: "0.0.0.0", Host: "VM-IP"},
		},
		{
			"loopback VM IP",
			map[string]string{"listen": "0.0.0.0", "host-ip": "127.0.0.1"},
			Network{Listen: "0.0.0.0", Host: "VM-IP"},
		},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got, err := ReadNetwork(writeNetworkDir(t, tt.files))
			require.NoError(t, err)
			assert.Equal(t, tt.want, got)
		})
	}
}

func TestReadNetworkMissingDirectory(t *testing.T) {
	got, err := ReadNetwork(filepath.Join(t.TempDir(), "absent"))
	require.NoError(t, err)
	assert.Equal(t, Network{Listen: "0.0.0.0", Host: "VM-IP"}, got)
}

func TestReadNetworkRejectsNonIPv4(t *testing.T) {
	for _, listen := range []string{"::", "::ffff:10.0.0.1", "010.0.0.1", "abc"} {
		t.Run(listen, func(t *testing.T) {
			dir := writeNetworkDir(t, map[string]string{"listen": listen})
			_, err := ReadNetwork(dir)
			require.Error(t, err)
			assert.Contains(t, err.Error(), "listen")
			assert.Contains(t, err.Error(), filepath.Join(dir, "listen"))
		})
	}
}
