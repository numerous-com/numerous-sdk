package init

import (
	"path/filepath"
	"testing"

	"github.com/stretchr/testify/assert"
	"numerous.com/cli/internal/manifest"
	"numerous.com/cli/internal/test"
	"numerous.com/cli/internal/wizard"
)

func TestInitialize(t *testing.T) {
	appName := "App name"
	appDesc := "App description"
	appLibraryKey := "streamlit"
	appFile := "app.py"
	appRequirementsFile := "requirements.txt"

	t.Run("initializes python app", func(t *testing.T) {
		appdir := t.TempDir()

		asker := wizard.StubAsker{wizard.UseFolderQuestion(appdir): true}
		params := InitializeParams{
			AppDir:           appdir,
			Name:             appName,
			Desc:             appDesc,
			LibraryKey:       appLibraryKey,
			AppFile:          appFile,
			RequirementsFile: appRequirementsFile,
		}
		_, err := Initialize(asker, params)

		assert.NoError(t, err)
		assert.FileExists(t, filepath.Join(appdir, "numerous.toml"))
		assert.FileExists(t, filepath.Join(appdir, appFile))
		assert.FileExists(t, filepath.Join(appdir, appRequirementsFile))
		assert.FileExists(t, filepath.Join(appdir, ".gitignore"))
		m, err := manifest.Load(filepath.Join(appdir, "numerous.toml"))
		if assert.NoError(t, err) {
			assert.Equal(t, appName, m.Name)
			assert.Equal(t, appDesc, m.Description)
			assert.Equal(t, appLibraryKey, m.Python.Library.Key)
		}
	})

	t.Run("given appdir with manifest file returns error", func(t *testing.T) {
		appdir := t.TempDir()
		test.WriteFile(t, filepath.Join(appdir, "numerous.toml"), []byte("manifest contet"))

		asker := wizard.StubAsker{wizard.UseFolderQuestion(appdir): true}
		params := InitializeParams{AppDir: appdir}
		_, err := Initialize(asker, params)

		assert.ErrorIs(t, err, ErrAppAlreadyInitialized)
	})

	t.Run("given invalid library key it returns error", func(t *testing.T) {
		appdir := t.TempDir()

		asker := wizard.StubAsker{wizard.UseFolderQuestion(appdir): true}
		params := InitializeParams{
			AppDir:           appdir,
			Name:             appName,
			Desc:             appDesc,
			LibraryKey:       "some-unsupported-library",
			AppFile:          appFile,
			RequirementsFile: appRequirementsFile,
		}
		_, err := Initialize(asker, params)

		assert.ErrorIs(t, err, manifest.ErrUnsupportedLibrary)
	})

	t.Run("initializes public prebuilt docker image app from flags", func(t *testing.T) {
		appdir := t.TempDir()

		params := InitializeParams{
			AppDir:      appdir,
			Name:        appName,
			Desc:        appDesc,
			DockerImage: "ghcr.io/acme/my-app:1.4.2",
			DockerPort:  8080,
		}
		_, err := Initialize(wizard.StubAsker{}, params)

		assert.NoError(t, err)
		assert.FileExists(t, filepath.Join(appdir, "numerous.toml"))
		assert.FileExists(t, filepath.Join(appdir, ".gitignore"))
		assert.NoFileExists(t, filepath.Join(appdir, "Dockerfile"))
		assert.NoFileExists(t, filepath.Join(appdir, "app.py"))
		assert.NoFileExists(t, filepath.Join(appdir, "requirements.txt"))

		m, err := manifest.Load(filepath.Join(appdir, "numerous.toml"))
		if assert.NoError(t, err) {
			assert.Equal(t, appName, m.Name)
			assert.Equal(t, uint(8080), m.Port)
			assert.Nil(t, m.Python)
			if assert.NotNil(t, m.Docker) {
				assert.Equal(t, "ghcr.io/acme/my-app:1.4.2", m.Docker.Image)
				assert.Nil(t, m.Docker.Registry)
			}
		}
	})

	t.Run("initializes private prebuilt docker image app from flags", func(t *testing.T) {
		appdir := t.TempDir()

		params := InitializeParams{
			AppDir:                 appdir,
			Name:                   appName,
			Desc:                   appDesc,
			LibraryKey:             manifest.DockerImageLibraryKey,
			DockerImage:            "ghcr.io/acme/private-app:1.4.2",
			DockerRegistryUsername: "acme-bot",
			DockerRegistryTokenEnv: "GHCR_TOKEN",
			DockerPort:             8080,
		}
		_, err := Initialize(wizard.StubAsker{}, params)

		assert.NoError(t, err)
		m, err := manifest.Load(filepath.Join(appdir, "numerous.toml"))
		if assert.NoError(t, err) && assert.NotNil(t, m.Docker) && assert.NotNil(t, m.Docker.Registry) {
			assert.Equal(t, "ghcr.io/acme/private-app:1.4.2", m.Docker.Image)
			assert.Equal(t, "acme-bot", m.Docker.Registry.Username)
			assert.Equal(t, "GHCR_TOKEN", m.Docker.Registry.TokenEnv)
		}
	})

	t.Run("rejects conflicting docker-image and dockerfile flags", func(t *testing.T) {
		appdir := t.TempDir()

		_, err := Initialize(wizard.StubAsker{}, InitializeParams{
			AppDir:      appdir,
			Name:        appName,
			Dockerfile:  "Dockerfile",
			DockerImage: "ghcr.io/acme/my-app:1.4.2",
			DockerPort:  8080,
		})

		assert.ErrorIs(t, err, manifest.ErrDockerImageWithDockerfile)
	})

	t.Run("rejects registry flags without docker image", func(t *testing.T) {
		appdir := t.TempDir()

		_, err := Initialize(wizard.StubAsker{}, InitializeParams{
			AppDir:                 appdir,
			Name:                   appName,
			LibraryKey:             manifest.DockerfileLibraryKey,
			Dockerfile:             "Dockerfile",
			DockerContext:          ".",
			DockerRegistryUsername: "acme-bot",
			DockerPort:             8080,
		})

		assert.ErrorIs(t, err, manifest.ErrDockerRegistryWithoutImage)
	})

	t.Run("treats whitespace-only docker-image flag as unset", func(t *testing.T) {
		appdir := t.TempDir()

		_, err := Initialize(wizard.StubAsker{}, InitializeParams{
			AppDir:      appdir,
			Name:        appName,
			DockerImage: "   ",
			DockerPort:  8080,
		})

		assert.Error(t, err)
		assert.NoFileExists(t, filepath.Join(appdir, "numerous.toml"))

		_, err = Initialize(wizard.StubAsker{}, InitializeParams{
			AppDir:                 appdir,
			Name:                   appName,
			DockerImage:            "   ",
			DockerRegistryUsername: "acme-bot",
			DockerPort:             8080,
		})

		assert.ErrorIs(t, err, manifest.ErrDockerRegistryWithoutImage)
		assert.NoFileExists(t, filepath.Join(appdir, "numerous.toml"))
	})
}
