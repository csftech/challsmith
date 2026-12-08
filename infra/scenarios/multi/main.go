// Command multi deploys several Docker containers on a per-instance network.
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"maps"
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

	cfg, err := scenario.ParseMulti(req.Config.Additional)
	if err != nil {
		return err
	}
	id := req.Config.Identity
	flag := scenario.BuildFlag(id, cfg.Common)

	net, err := docker.NewNetwork(req.Ctx, "network", &docker.NetworkArgs{
		Name:     pulumi.String("challenge-" + id),
		Internal: pulumi.BoolPtr(false),
	}, opts...)
	if err != nil {
		return err
	}

	// One volume per distinct (source, path). Docker only fills an empty volume from the image, so the
	// source image is part of the name: a republish with a new image gives running instances a fresh copy.
	images := map[string]string{}
	for _, s := range cfg.Services {
		images[s.Name] = s.Image
	}
	vols := map[string]map[string]*docker.Volume{} // source -> path -> volume
	for _, s := range cfg.Services {
		m := s.Mount
		if m == nil || vols[m.From][m.Path] != nil {
			continue
		}
		sum := sha256.Sum256([]byte(images[m.From] + "\n" + m.Path))
		h := hex.EncodeToString(sum[:])[:12]
		v, err := docker.NewVolume(req.Ctx, "volume-"+m.From+"-"+h, &docker.VolumeArgs{
			Name: pulumi.String("challenge-" + id + "-" + m.From + "-" + h),
		}, opts...)
		if err != nil {
			return err
		}
		if vols[m.From] == nil {
			vols[m.From] = map[string]*docker.Volume{}
		}
		vols[m.From][m.Path] = v
	}

	var entry *docker.Container
	var entryProto string
	byName := map[string]*docker.Container{}
	// Services without a mount first, so a mounter listed before its source can still depend on it.
	for _, mounting := range []bool{false, true} {
		for _, s := range cfg.Services {
			if (s.Mount != nil) != mounting {
				continue
			}
			img, err := docker.NewRemoteImage(req.Ctx, "image-"+s.Name, &docker.RemoteImageArgs{
				Name:        pulumi.String(s.Image),
				KeepLocally: pulumi.BoolPtr(true),
			}, opts...)
			if err != nil {
				return err
			}

			// Containers start from the image tag, not the image id in the state: a republish re-pushes the
			// image under the same tag with a new id and Docker collects the old one, so a container
			// re-created later (a mount change, an env change) would otherwise point at an id that is gone.
			args := &docker.ContainerArgs{
				Name:    pulumi.String("challenge-" + id + "-" + s.Name),
				Image:   img.Name,
				Envs:    pulumi.ToStringArray(scenario.ContainerEnv(s.Env, flag)),
				Memory:  pulumi.Int(cfg.MemoryMB),
				Cpus:    pulumi.String(strconv.FormatFloat(cfg.CPUs, 'f', -1, 64)),
				Restart: pulumi.String("no"),
				Rm:      pulumi.Bool(false),
				NetworksAdvanced: docker.ContainerNetworksAdvancedArray{&docker.ContainerNetworksAdvancedArgs{
					Name:    net.Name,
					Aliases: pulumi.StringArray{pulumi.String(s.Name)},
				}},
			}
			if s.Entry {
				args.Ports = docker.ContainerPortArray{&docker.ContainerPortArgs{
					Internal: pulumi.Int(s.Port),
					Ip:       pulumi.String(network.Listen),
					Protocol: pulumi.String("tcp"),
				}}
			}
			copts := opts
			if m := s.Mount; m != nil {
				// NoCopy: only the source fills the volume; Docker copying this image into it would race the running source.
				args.Mounts = docker.ContainerMountArray{&docker.ContainerMountArgs{
					Type:          pulumi.String("volume"),
					Source:        vols[m.From][m.Path].Name,
					Target:        pulumi.String(m.Path),
					ReadOnly:      pulumi.Bool(!m.RW),
					VolumeOptions: &docker.ContainerMountVolumeOptionsArgs{NoCopy: pulumi.Bool(true)},
				}}
				copts = append(slices.Clone(opts), pulumi.DependsOn([]pulumi.Resource{byName[m.From]}))
				copts = append(copts, replaceOnMountChange()...)
			} else if paths := slices.Sorted(maps.Keys(vols[s.Name])); len(paths) > 0 {
				var vs docker.ContainerVolumeArray
				for _, p := range paths {
					vs = append(vs, &docker.ContainerVolumeArgs{
						ContainerPath: pulumi.String(p),
						VolumeName:    vols[s.Name][p].Name,
					})
				}
				args.Volumes = vs
				copts = append(slices.Clone(opts), replaceOnMountChange()...)
			}
			c, err := docker.NewContainer(req.Ctx, "container-"+s.Name, args, copts...)
			if err != nil {
				return err
			}
			byName[s.Name] = c
			if s.Entry {
				entry, entryProto = c, cfg.Protocol
			}
		}
	}

	inputs := []any{entry.Ports}
	for _, s := range cfg.Services {
		inputs = append(inputs, byName[s.Name].ID())
	}
	// The apply blocks until the containers are healthy or the wait is over; the link is given either way.
	resp.ConnectionInfo = pulumi.All(inputs...).ApplyT(func(values []any) (string, error) {
		ports := values[0].([]docker.ContainerPort)
		if len(ports) == 0 || ports[0].External == nil {
			return "", fmt.Errorf("entry container has no published port")
		}
		var targets []scenario.Target
		for i, s := range cfg.Services {
			// values[0] is the entry's ports, then one container id per service.
			id := string(values[i+1].(pulumi.ID))
			targets = append(targets, scenario.Target{Name: s.Name, ID: id})
		}
		for _, note := range scenario.WaitHealthy(targets, wait, pollInterval, inspectContainer) {
			req.Ctx.Log.Warn(note, nil)
		}
		return scenario.ConnectionInfo(entryProto, network.Host, *ports[0].External), nil
	}).(pulumi.StringOutput)
	resp.Flags = pulumi.ToStringArray([]string{flag}).ToStringArrayOutput()
	return nil
}

// Docker cannot change a container's mounts, so a new volume must re-create the containers using it.
// The container names are fixed, hence delete first: create first would collide on the name.
func replaceOnMountChange() []pulumi.ResourceOption {
	return []pulumi.ResourceOption{
		pulumi.ReplaceOnChanges([]string{"mounts", "volumes"}),
		pulumi.DeleteBeforeReplace(true),
	}
}
