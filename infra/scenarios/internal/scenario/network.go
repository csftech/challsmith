package scenario

import (
	"errors"
	"fmt"
	"io/fs"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
)

// NetworkDir is where the host writes the listen address, the VM IP and the wait limit (wait-timeout);
// chall-manager mounts it read-only.
const NetworkDir = "/etc/challsmith/net"

const (
	unknownVMIP    = "VM-IP"
	localhostHost  = "localhost"
	localhostIP    = "127.0.0.1"
	listenFileName = "listen"
	hostIPFileName = "host-ip"
)

// Network says where the entry port listens and which host the connection info shows.
type Network struct {
	Listen string // IPv4 address the published port binds to, e.g. "0.0.0.0"
	Host   string // "localhost", the VM IP, the listen address, or "VM-IP"
}

// ReadNetwork reads the listen address and the VM IP from dir. A missing file counts as an empty one.
func ReadNetwork(dir string) (Network, error) {
	listenPath := filepath.Join(dir, listenFileName)
	listenText, err := readTrimmed(listenPath)
	if err != nil {
		return Network{}, err
	}

	listen := netip.IPv4Unspecified()
	if listenText != "" {
		listen, err = netip.ParseAddr(listenText)
		if err != nil || !listen.Is4() {
			return Network{}, fmt.Errorf("listen address %q in %s is not an IPv4 address", listenText, listenPath)
		}
	}

	// "localhost" resolves to 127.0.0.1 only, so other 127.x addresses must show themselves
	switch {
	case listen.String() == localhostIP:
		return Network{Listen: listen.String(), Host: localhostHost}, nil
	case !listen.IsUnspecified():
		return Network{Listen: listen.String(), Host: listen.String()}, nil
	}
	return Network{Listen: listen.String(), Host: readVMIP(dir)}, nil
}

// readVMIP is display only, so anything unusable falls back to the placeholder instead of failing the deploy.
func readVMIP(dir string) string {
	text, err := readTrimmed(filepath.Join(dir, hostIPFileName))
	if err != nil {
		return unknownVMIP
	}
	addr, err := netip.ParseAddr(text)
	if err != nil || !addr.Is4() || addr.IsLoopback() || addr.IsUnspecified() {
		return unknownVMIP
	}
	return addr.String()
}

func readTrimmed(path string) (string, error) {
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(data)), nil
}
