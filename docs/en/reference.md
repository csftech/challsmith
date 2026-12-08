English | [繁體中文](../zh-TW/reference.md)

# Reference

This page is for authors who create a challenge by hand in the CTFd admin UI instead of the web app, and for anyone who needs the exact `additional` keys and how the flag reaches the container. For the normal workflow see [Authoring challenges](authoring.md).

## Create a challenge manually

1. Build the challenge image and push it to the local registry, for example `docker build -t localhost:5000/challsmith/my-chall:v1 .` and `docker push localhost:5000/challsmith/my-chall:v1`.
   Run these as `aps` (or another docker group user). The `tests/e2e/fixtures/` directory has working challenges.
2. In CTFd, go to Admin, then Challenges, then create a challenge of type `dynamic_iac`. Fill in name, category, description and points as usual.
3. Set the scenario to `registry:5000/challsmith/scenarios/single:v1` or `registry:5000/challsmith/scenarios/multi:v1`.
4. Add the `additional` keys from the tables below. The image in `image` or `services` is the one pushed in step 1, referenced as `localhost:5000/...`.
5. Do not add a static flag. The plugin accepts both the static flag and the instance flag, so a static flag would let everyone pass with the same string.

## How the image reads the flag

Every container gets the environment variable `FLAG`, for example `CTF{php_strcmp_array_3f9a1c07e2b84d65}`: the template body, an underscore and the instance identity (chall-manager's 64-bit random value).

- Two instances practically never get the same flag, however short the template is.
- The flag stays the same while the instance lives, and an admin can tell from a submitted flag which instance it belongs to.
- The flag differs per instance, including after the same trainee deletes and reopens an instance.
- The image must not contain the flag. Its entrypoint or code reads `FLAG` at start, for example writing it to `/flag.txt` or into a database.
- In a multi challenge every service receives `FLAG`, and a `FLAG` set in the `env` of a service is overridden.

## Keys for single

| Key | Meaning | Default |
|---|---|---|
| `image` | Full image reference, for example `localhost:5000/challsmith/my-chall:v1` | required |
| `flag` | Flag template body, for example `php_strcmp_array` | required |
| `port` | Service port inside the container (1-65535) | `80` |
| `protocol` | `http` gives `http://<host>:<port>`, `tcp` gives `nc <host> <port>`. `<host>` is the VM IP for the default listen address `0.0.0.0` (the placeholder `VM-IP` if none was detected), `localhost` only for `127.0.0.1`, and the address itself otherwise | `http` |
| `flag_prefix` | Outer flag format, giving `CTF{...}` | `CTF` |
| `memory` | Memory limit, an integer with suffix `m` or `g`, for example `256m`, `1g` | `256m` |
| `cpus` | CPU limit, a number greater than 0 | `0.5` |

An empty `flag_prefix` (including a stored challenge that was saved with an empty field before this release) falls back to the scenario default `CTF`, so such a challenge produces `CTF{...}` flags after it is republished. A challenge created by hand in CTFd without `flag_prefix` also gets `CTF`.

## Keys for multi

`flag`, `flag_prefix`, `protocol`, `memory` and `cpus` work as in single, and the limits apply to each container. `services` is required and is a JSON string holding a list:

```json
[
  {"name": "web", "image": "localhost:5000/challsmith/sqli-1-web:ab12", "port": 80, "entry": true},
  {"name": "php", "image": "localhost:5000/challsmith/sqli-1-php:ab12"},
  {"name": "db",  "image": "mariadb:11", "env": {"MARIADB_ROOT_PASSWORD": "x"}}
]
```

| Service field | Meaning |
|---|---|
| `name` | Required. Lowercase letters, digits and `-`, unique. Also the network alias the other services connect to. |
| `image` | Required. |
| `entry` | Exactly one service must be `true`. Only it is published, on a random port bound to the configured listen address (default `0.0.0.0`). |
| `port` | Required for the entry service (1-65535). |
| `env` | Optional extra environment variables. |
| `mount` | Optional, `{"from": "<service>", "path": "/absolute/path"}` plus optional `"rw": true`, with the same rules as "Mount" in the editor (see [Mounting another service's folder](authoring.md#mounting-another-services-folder)). Each instance gets its own volume, filled from the source service's image at that path, and this service mounts it read-only unless `rw` is true. |
| `wait` | Optional. `true` waits for this container to be healthy, and its image must have a `HEALTHCHECK`, otherwise the instance fails (see [Waiting for healthy containers](authoring.md#waiting-for-healthy-containers)). Publishing sets it automatically from the image. |
