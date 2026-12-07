package scenario

import "fmt"

func ConnectionInfo(protocol, host string, hostPort int) string {
	if protocol == "tcp" {
		return fmt.Sprintf("nc %s %d", host, hostPort)
	}
	return fmt.Sprintf("http://%s:%d", host, hostPort)
}
