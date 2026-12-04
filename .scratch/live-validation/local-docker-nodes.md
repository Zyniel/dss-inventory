# Local Docker nodes

DSS Design nodes run on this workstation by `dss-docker-bootstrap` (`K:\Projects\dss-docker-bootstrap\instances\`),
for live runs before a CDP node. As of 2026-12-04:

| DSS | URL | Container | Code envs |
|---|---|---|---|
| 13.4.4 | `http://127.0.0.1:10000` | `dss-13-4-4-dss-1` | 3 Python 3.9 envs |
| 13.0.0 | `http://127.0.0.1:10005` | `dss-13-0-0-dss-1` | none |
| 15.2.0 | none: no port published, no host network | `dss-15-2-0-dss-1` | skipped |

Give each node a settings file at the repository root, git-ignored: `.env` for the one used by default, `.env.<node>`
for the others. Then pass the file to either workstation tool:

```text
DKU_DSS_URL = "http://127.0.0.1:10005"
DKU_API_KEY = "<key>"
```

```powershell
uv run python scripts/run_against_node.py --node-label dss-13-0-0 --env-file .env.dss-13-0-0
```

To create an admin API key, run `dsscli` in the container. From Git Bash, `MSYS_NO_PATHCONV=1` keeps the
`/home/...` path as it is (without it Git Bash rewrites it to a Windows path and `docker exec` exits 127):

```bash
MSYS_NO_PATHCONV=1 docker exec dss-13-0-0-dss-1 /home/dataiku/dss/bin/dsscli api-key-create --output json --admin true --label inventory-dev
```

The JSON gives the key and its id; delete the key when done with `dsscli api-key-delete <id>`. To probe a node with
`curl`, use basic auth (`-u <key>:`): 13.0.0 rejects a Bearer header. `dataikuapi` uses basic auth.
