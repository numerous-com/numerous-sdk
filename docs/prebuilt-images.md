# Deploying a prebuilt Docker image

If you already build and push your app's Docker image in your own CI pipeline or
container registry (such as GitHub Container Registry, Docker Hub, or GitLab
Container Registry), you can deploy that image directly to Numerous without
providing a `Dockerfile`.

When you run `numerous deploy`, the platform pulls your image, stores an
immutable copy for the new app version, and runs it just like an image built by
Numerous. Each deployed version stays pinned to the exact image that was pulled,
even if the tag in your registry is later moved to a newer image.

## Image requirements

Before deploying a prebuilt image, make sure it meets these requirements:

- **Architecture:** Built for `linux/amd64`, or a multi-platform image that
  includes `linux/amd64`. If you build locally on Apple Silicon (ARM64), pass
  `--platform linux/amd64` to `docker build` / `docker buildx build`.
- **Port:** Exposes and serves your app on the `port` configured in
  `numerous.toml` (just like an app built from a `Dockerfile`).
- **Image reference:** Any valid Docker image reference:
  - Tagged: `ghcr.io/acme/my-app:1.4.2`
  - Pinned by digest: `ghcr.io/acme/my-app@sha256:...`
  - Untagged: `ghcr.io/acme/my-app` (defaults to `latest`)

## Initialize a prebuilt image app

### Interactive wizard

Run `numerous init` in your app directory and choose **Prebuilt Docker image**
when prompted for the app library:

```bash
numerous init
```

The wizard will ask for:

1. Your app name and description.
2. The Docker image reference (for example, `ghcr.io/acme/my-app:1.4.2`).
3. The container port your app listens on.
4. Whether the image requires private registry credentials — and if so, the
   registry username and the `.env` secret variable name holding the token.

Unlike a `Dockerfile` or Python app, initializing a prebuilt image app only
creates `numerous.toml`, a placeholder cover image, and `.gitignore` (it does
not generate an example `Dockerfile`, `app.py`, or `requirements.txt`).

### Non-interactive flags

You can also initialize an app directly with CLI flags:

=== "Public registry"

    ```bash
    numerous init \
      --name "My Prebuilt App" \
      --description "Deployed from GHCR" \
      --docker-image "ghcr.io/acme/my-app:1.4.2" \
      --docker-port 8080
    ```

=== "Private registry"

    ```bash
    numerous init \
      --name "My Private App" \
      --description "Deployed from private GHCR" \
      --app-library docker-image \
      --docker-image "ghcr.io/acme/my-app:1.4.2" \
      --docker-port 8080 \
      --docker-registry-username "acme-bot" \
      --docker-registry-token-env "GHCR_TOKEN"
    ```

## Configure `numerous.toml`

### Public image

Set `image` inside the `[docker]` table instead of `dockerfile` and `context`:

```toml
name = "My Prebuilt App"
description = "Deployed from an external container registry."
cover_image = "app_cover.jpg"
exclude = ["*venv", "venv*", ".git", ".env"]
port = 8080

[docker]
image = "ghcr.io/acme/my-app:1.4.2"

[deploy]
organization = "my-organization-slug"
app = "my-prebuilt-app"
```

### Private registry

For a private image, add a `[docker.registry]` table with your registry
`username` and `token_env` — the name of the secret variable in `.env` that
holds the registry password or access token:

```toml
name = "My Private App"
description = "Deployed from a private container registry."
cover_image = "app_cover.jpg"
exclude = ["*venv", "venv*", ".git", ".env"]
port = 8080

[docker]
image = "ghcr.io/acme/my-app:1.4.2"

[docker.registry]
username = "acme-bot"
token_env = "GHCR_TOKEN"

[deploy]
organization = "my-organization-slug"
app = "my-private-app"
```

Then place the token in `.env` in the same folder as `numerous.toml`:

```text
GHCR_TOKEN=ghp_...
```

!!! warning "Keep tokens out of `numerous.toml` and use read-only scopes"
    - Never write the registry token directly in `numerous.toml`, and keep
      `.env` out of version control (`.gitignore`) and out of the upload archive
      (`exclude` in `numerous.toml`).
    - Like all secrets in `.env`, the registry token is also available to the
      running app container as an environment variable. Use a **read-only**
      token scoped solely to pulling images — for example, a GitHub token with
      only `read:packages`, or a Docker Hub read-only access token.

#### Common registry setups

| Registry | Example `image` | Typical `username` | Recommended token scope |
| --- | --- | --- | --- |
| GitHub Container Registry (GHCR) | `ghcr.io/<org>/<image>:<tag>` | GitHub username or bot account | Classic PAT with `read:packages` (or fine-grained/package token) |
| Docker Hub | `<org>/<image>:<tag>` or `docker.io/<org>/<image>:<tag>` | Docker Hub username | Read-only Personal Access Token |
| GitLab Container Registry | `registry.gitlab.com/<group>/<project>:<tag>` | Deploy token username | Deploy token with `read_registry` |

## Deploy and update

Deploy your app with the standard CLI command (use `-v` to stream pull
progress):

```bash
numerous deploy -v
```

Before registering a version or uploading files, the CLI validates your
`[docker]` configuration and checks that the `token_env` variable referenced in
`[docker.registry]` is set and non-empty in `.env`.

To roll out a new build:

1. Push the new image tag (or obtain its `@sha256:...` digest).
2. Update `image` in `numerous.toml` (or re-deploy if pulling a moving tag such
   as `:latest`).
3. Run `numerous deploy`.

## Deploying from GitHub Actions

A common workflow is to build and push your `linux/amd64` image in GitHub
Actions and then trigger `numerous deploy` with the exact digest or commit tag:

```yaml
name: Build and deploy to Numerous

on:
  push:
    branches:
      - main

jobs:
  build-and-deploy:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      packages: write

    steps:
      - uses: actions/checkout@v4

      - name: Log in to GHCR
        uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: Build and push image (linux/amd64)
        id: build
        uses: docker/build-push-action@v6
        with:
          context: .
          platforms: linux/amd64
          push: true
          tags: ghcr.io/${{ github.repository }}:${{ github.sha }}

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install Numerous CLI
        run: pip install numerous

      - name: Pin image digest and write .env for private pull
        env:
          IMAGE_REF: ghcr.io/${{ github.repository }}@${{ steps.build.outputs.digest }}
          GHCR_READ_TOKEN: ${{ secrets.GHCR_READ_TOKEN }}
        run: |
          python - <<'PY'
          import os, pathlib, re

          path = pathlib.Path("numerous.toml")
          content = path.read_text()
          image_ref = os.environ["IMAGE_REF"]
          updated, count = re.subn(
              r'(?m)^(\s*image\s*=\s*)"[^"]*"',
              rf'\1"{image_ref}"',
              content,
              count=1,
          )
          if count != 1:
              raise SystemExit("Expected an image = \"...\" line in numerous.toml")
          path.write_text(updated)
          PY
          # Omit this line if your GHCR package is public
          printf 'GHCR_TOKEN=%s\n' "$GHCR_READ_TOKEN" >> .env

      - name: Deploy to Numerous
        env:
          NUMEROUS_ACCESS_TOKEN: ${{ secrets.NUMEROUS_ACCESS_TOKEN }}
        run: |
          numerous deploy \
            --app "${{ secrets.APP_SLUG }}" \
            --organization "${{ secrets.ORGANIZATION_SLUG }}" \
            --version "${{ github.sha }}" \
            --verbose
```

!!! tip "Use a dedicated read-only token for private GHCR packages"
    In the example above, `secrets.GITHUB_TOKEN` is used only during the build
    step to push to GHCR, while `secrets.GHCR_READ_TOKEN` is a separate
    read-only token (`read:packages`) written to `.env` so Numerous can pull the
    private image without exposing write permissions to the running app.

See [Deploying your app with GitHub Actions](github-actions.md) for how to
create `NUMEROUS_ACCESS_TOKEN` and find your `ORGANIZATION_SLUG`.

## Limitations and troubleshooting

- **Mutually exclusive sections:** `[docker]` `image` cannot be combined with
  `dockerfile`, `context`, or a `[python]` section. `[docker.registry]` can only
  be used when `[docker]` `image` is set, and requires both `username` and
  `token_env`.
- **Task images:** Background tasks declared with `[[tasks]]` that define their
  own `[tasks.docker]` image still require a `dockerfile` and cannot use a
  prebuilt `image`.
- **Missing registry token:** If `numerous deploy` reports
  `Missing registry token secret "<NAME>"`, verify that `.env` exists in your app
  directory and defines `<NAME>=<your-token>` with a non-empty value.
- **Exec format error / crash on startup:** Confirm the image was built for
  `linux/amd64` and that your app listens on `0.0.0.0:<port>` matching `port` in
  `numerous.toml`.

For additional platform details, see the
[platform Dockerfile & prebuilt image documentation](https://www.numerous.com/docs/app-overview/app-engines/dockerfile).
