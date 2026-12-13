package scenario

import (
	"crypto/sha256"
	"encoding/hex"

	"github.com/pulumi/pulumi-docker/sdk/v5/go/docker"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"
)

// A Linux interface name holds at most 15 characters: "chal-" plus 10 hex digits.
const (
	bridgeNamePrefix = "chal-"
	bridgeNameDigits = 10
)

// BridgeName is the host interface name of the instance's network, derived from the identity.
// The host firewall matches instance traffic by this name, so it must be stable and unique.
func BridgeName(identity string) string {
	sum := sha256.Sum256([]byte(identity))
	return bridgeNamePrefix + hex.EncodeToString(sum[:])[:bridgeNameDigits]
}

// NewInstanceNetwork creates the instance's own network under a fixed bridge name.
// The network name is fixed too, so a replacement must delete first: create first would collide on the name.
func NewInstanceNetwork(ctx *pulumi.Context, identity string, opts ...pulumi.ResourceOption) (*docker.Network, error) {
	opts = append(opts, pulumi.DeleteBeforeReplace(true))
	return docker.NewNetwork(ctx, "network", &docker.NetworkArgs{
		Name:     pulumi.String("challenge-" + identity),
		Internal: pulumi.BoolPtr(false),
		Options: pulumi.StringMap{
			"com.docker.network.bridge.name": pulumi.String(BridgeName(identity)),
		},
	}, opts...)
}

// ContainerDNS makes outside names fail fast. Docker's embedded DNS sends its upstream queries
// from the host, and nothing listens on the host's 127.0.0.1:53, while service names on the
// instance network still resolve.
func ContainerDNS() pulumi.StringArray {
	return pulumi.StringArray{pulumi.String("127.0.0.1")}
}

// ContainerDNSOptions caps how long the C library resolver waits for an outside name. Docker's
// embedded DNS answers SERVFAIL at once, but musl keeps waiting for its 5 s timeout after that;
// one second and one attempt end it sooner, and service names are answered at once anyway.
func ContainerDNSOptions() pulumi.StringArray {
	return pulumi.StringArray{pulumi.String("timeout:1"), pulumi.String("attempts:1")}
}
