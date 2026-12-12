package scenario

import "sort"

// forcedEnv is set in every challenge container. Proxies are blanked so they never reach a
// challenge, even from the image ENV. NO_PROXY is "*" because some clients (mongosh 2.x for one)
// treat an empty ALL_PROXY as a proxy and fail to connect; "*" tells every client to go direct.
var forcedEnv = map[string]string{
	"HTTP_PROXY":  "",
	"HTTPS_PROXY": "",
	"ALL_PROXY":   "",
	"http_proxy":  "",
	"https_proxy": "",
	"all_proxy":   "",
	"NO_PROXY":    "*",
	"no_proxy":    "*",
}

// ContainerEnv builds the sorted KEY=value env of a challenge container. The service's own env
// cannot override forcedEnv, and FLAG is set last.
func ContainerEnv(svc map[string]string, flag string) []string {
	env := map[string]string{}
	for k, v := range svc {
		env[k] = v
	}
	for k, v := range forcedEnv {
		env[k] = v
	}
	env["FLAG"] = flag
	out := make([]string, 0, len(env))
	for k, v := range env {
		out = append(out, k+"="+v)
	}
	sort.Strings(out)
	return out
}
