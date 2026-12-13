// Command single deploys one Docker container per challenge instance.
package main

import (
	"fmt"
	"slices"
	"strconv"
	"time"

	sdk "github.com/ctfer-io/chall-manager/sdk"
	"github.com/pulumi/pulumi-docker/sdk/v5/go/docker"
	"github.com/pulumi/pulumi/sdk/v3/go/pulumi"

	"github.com/csftech/challsmith/infra/scenarios/internal/scenario"
)

func main() { sdk.Run(deploy) }

// networkDir is a variable so tests can point it at a temporary directory.
var networkDir = scenario.NetworkDir

// inspectContainer and pollInterval are variables so tests can fake Docker and speed up the wait.
var (
	inspectContainer scenario.Inspector = scenario.InspectDocker
	pollInterval                        = time.Second
)

func deploy(req *sdk.Request, resp *sdk.Response, opts ...pulumi.ResourceOption) error {
	network, err := scenario.ReadNetwork(networkDir)
	if err != nil {
		return err
	}
	wait := scenario.ReadWait(networkDir)

	cfg, err := scenario.ParseSingle(req.Config.Additional)
	if err != nil {
		return err
	}
	flag := scenario.BuildFlag(req.Config.Identity, cfg.Common)

	img, err := docker.NewRemoteImage(req.Ctx, "image", &docker.RemoteImageArgs{
		Name:        pulumi.String(cfg.Image),
		KeepLocally: pulumi.BoolPtr(true),
	}, opts...)
	if err != nil {
		return err
	}

	net, err := scenario.NewInstanceNetwork(req.Ctx, req.Config.Identity, opts...)
	if err != nil {
		return err
	}

	// The container name is fixed, hence delete first when it is replaced.
	copts := append(slices.Clone(opts), pulumi.DeleteBeforeReplace(true))
	c, err := docker.NewContainer(req.Ctx, "container", &docker.ContainerArgs{
		Name: pulumi.String("challenge-" + req.Config.Identity),
		// The image tag, not the id in the state: a republish re-pushes the image under the same tag
		// with a new id and Docker collects the old one, so a re-created container would point at nothing.
		Image:   img.Name,
		Envs:    pulumi.ToStringArray(scenario.ContainerEnv(nil, flag)),
		Memory:  pulumi.Int(cfg.MemoryMB),
		Cpus:    pulumi.String(strconv.FormatFloat(cfg.CPUs, 'f', -1, 64)),
		Restart: pulumi.String("no"),
		Rm:      pulumi.Bool(false),
		Dns:     scenario.ContainerDNS(),
		DnsOpts: scenario.ContainerDNSOptions(),
		NetworksAdvanced: docker.ContainerNetworksAdvancedArray{&docker.ContainerNetworksAdvancedArgs{
			Name: net.Name,
		}},
		Ports: docker.ContainerPortArray{&docker.ContainerPortArgs{
			Internal: pulumi.Int(cfg.Port),
			Ip:       pulumi.String(network.Listen),
			Protocol: pulumi.String("tcp"),
		}},
	}, copts...)
	if err != nil {
		return err
	}

	// The apply blocks until the container is healthy or the wait is over; the link is given either way.
	resp.ConnectionInfo = pulumi.All(c.Ports, c.ID()).ApplyT(func(values []any) (string, error) {
		ports := values[0].([]docker.ContainerPort)
		id := string(values[1].(pulumi.ID))
		if len(ports) == 0 || ports[0].External == nil {
			return "", fmt.Errorf("container has no published port")
		}
		targets := []scenario.Target{{Name: "container", ID: id}}
		for _, note := range scenario.WaitHealthy(targets, wait, pollInterval, inspectContainer) {
			req.Ctx.Log.Warn(note, nil)
		}
		return scenario.ConnectionInfo(cfg.Protocol, network.Host, *ports[0].External), nil
	}).(pulumi.StringOutput)
	resp.Flags = pulumi.ToStringArray([]string{flag}).ToStringArrayOutput()
	return nil
}
