package init

import (
	"errors"
	"strings"

	"numerous.com/cli/internal/manifest"
	"numerous.com/cli/internal/output"
	"numerous.com/cli/internal/python"
	"numerous.com/cli/internal/wizard"
)

type InitializeParams struct {
	Name                   string
	Desc                   string
	AppDir                 string
	LibraryKey             string
	AppFile                string
	RequirementsFile       string
	Dockerfile             string
	DockerContext          string
	DockerImage            string
	DockerRegistryUsername string
	DockerRegistryTokenEnv string
	DockerPort             int
}

func Initialize(asker wizard.Asker, params InitializeParams) (*manifest.Manifest, error) {
	if exist, _ := manifest.ManifestExists(params.AppDir); exist {
		output.PrintError(
			"An app is already initialized in \"%s\"",
			"💡 You can initialize an app in another folder by specifying a\n"+
				"   path in the command, like below:\n\n"+
				"numerous init ./my-app-folder\n\n",
			params.AppDir,
		)

		return nil, ErrAppAlreadyInitialized
	}

	params.DockerImage = strings.TrimSpace(params.DockerImage)
	params.DockerRegistryUsername = strings.TrimSpace(params.DockerRegistryUsername)
	params.DockerRegistryTokenEnv = strings.TrimSpace(params.DockerRegistryTokenEnv)

	if params.DockerImage != "" && (params.Dockerfile != "" || params.DockerContext != "") {
		output.PrintError("Invalid Docker options", "%s", manifest.ErrDockerImageWithDockerfile.Error())
		return nil, manifest.ErrDockerImageWithDockerfile
	}

	if params.LibraryKey == "" && params.DockerImage != "" {
		params.LibraryKey = manifest.DockerImageLibraryKey
	}

	if (params.DockerRegistryUsername != "" || params.DockerRegistryTokenEnv != "") && params.DockerImage == "" && params.LibraryKey != manifest.DockerImageLibraryKey {
		output.PrintError("Invalid Docker registry options", "%s", manifest.ErrDockerRegistryWithoutImage.Error())
		return nil, manifest.ErrDockerRegistryWithoutImage
	}

	lib, err := manifest.GetLibraryByKey(params.LibraryKey)
	if params.LibraryKey != "" && params.LibraryKey != manifest.DockerfileLibraryKey && params.LibraryKey != manifest.DockerImageLibraryKey && errors.Is(err, manifest.ErrUnsupportedLibrary) {
		output.PrintError(
			"Unsupported library",
			"The specified library %s is not supported. Supported libraries are %s (or %s / %s).",
			params.LibraryKey,
			manifest.SupportedLibraryValuesList(),
			manifest.DockerfileLibraryKey,
			manifest.DockerImageLibraryKey,
		)

		return nil, err
	}

	if params.DockerImage != "" && params.LibraryKey == manifest.DockerfileLibraryKey {
		output.PrintError("Invalid Docker options", "%s", manifest.ErrDockerImageWithDockerfile.Error())
		return nil, manifest.ErrDockerImageWithDockerfile
	}

	if params.DockerImage != "" && params.LibraryKey != manifest.DockerImageLibraryKey {
		output.PrintError("Invalid Docker options", "%s", manifest.ErrDockerImageWithPython.Error())
		return nil, manifest.ErrDockerImageWithPython
	}

	runWizardParams := wizard.RunWizardParams{
		AppDir: params.AppDir,
		App: wizard.AppAnswers{
			Name:        params.Name,
			Description: params.Desc,
			LibraryKey:  params.LibraryKey,
			LibraryName: lib.Name,
		},
		Python: wizard.PythonAnswers{
			RequirementsFile: params.RequirementsFile,
			AppFile:          params.AppFile,
			Library:          lib,
		},
		Docker: wizard.DockerAnswers{
			Dockerfile:       params.Dockerfile,
			Context:          params.DockerContext,
			Image:            params.DockerImage,
			RegistryUsername: params.DockerRegistryUsername,
			RegistryTokenEnv: params.DockerRegistryTokenEnv,
			Port:             params.DockerPort,
		},
	}
	m, err := wizard.Run(asker, runWizardParams)
	if err != nil {
		output.PrintErrorDetails("Error running initialization wizard", err)
		return nil, err
	}

	if err := m.ValidateDocker(); err != nil {
		output.PrintError("Invalid Docker configuration", "%s", err.Error())
		return nil, err
	}

	if m.Python != nil && m.Python.Library.Key != "" {
		m.Python.Version = python.PythonVersion()
	}

	err = m.BootstrapFiles(params.AppDir)
	switch {
	case err == manifest.ErrEncodingManifest:
		output.PrintErrorDetails("Error encoding manifest file", err)
		return nil, err
	case err != nil:
		output.PrintErrorDetails("Error bootstrapping files.", err)
		return nil, err
	}

	return m, nil
}
