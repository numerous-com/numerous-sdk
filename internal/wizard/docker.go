package wizard

import (
	"errors"
	"strconv"
	"strings"

	"github.com/AlecAivazis/survey/v2"
	"github.com/AlecAivazis/survey/v2/terminal"
	"numerous.com/cli/internal/manifest"
)

const PrivateRegistryQuestion = "Does this image require private registry credentials?"

var (
	ErrPortInvalidValue = errors.New("invalid value")
	ErrPortMustBeNumber = errors.New("must be a number")
)

type DockerAnswers struct {
	Dockerfile       string
	Context          string
	Image            string
	RegistryUsername string
	RegistryTokenEnv string
	Port             int
}

func (d DockerAnswers) ToManifest() *manifest.Docker {
	if d.Image != "" {
		docker := &manifest.Docker{
			Image: strings.TrimSpace(d.Image),
		}
		if d.RegistryUsername != "" || d.RegistryTokenEnv != "" {
			docker.Registry = &manifest.Registry{
				Username: strings.TrimSpace(d.RegistryUsername),
				TokenEnv: strings.TrimSpace(d.RegistryTokenEnv),
			}
		}

		return docker
	}

	if d.Dockerfile == "" {
		return nil
	}

	return &manifest.Docker{
		Dockerfile: d.Dockerfile,
		Context:    d.Context,
	}
}

func dockerWizard(asker Asker, pas DockerAnswers) (DockerAnswers, error) {
	qs := []*survey.Question{}

	if pas.Dockerfile == "" {
		q := getFileQuestion("Dockerfile", "Select the Dockerfile", "Dockerfile", "")
		qs = append(qs, q)
	}

	if pas.Context == "" {
		q := getFolderQuestion("Context", "Select the Docker build context folder", ".")
		qs = append(qs, q)
	}

	if pas.Port == 0 {
		q := portQuestion()
		qs = append(qs, q)
	}

	if err := asker.Ask(qs, &pas); errors.Is(err, terminal.InterruptErr) {
		return pas, ErrStopInit
	}

	return pas, nil
}

func dockerImageWizard(asker Asker, das DockerAnswers) (DockerAnswers, error) {
	qs := []*survey.Question{}

	if das.Image == "" {
		qs = append(qs, imageQuestion())
	}

	if das.Port == 0 {
		qs = append(qs, portQuestion())
	}

	if len(qs) > 0 {
		if err := asker.Ask(qs, &das); errors.Is(err, terminal.InterruptErr) {
			return das, ErrStopInit
		} else if err != nil {
			return das, err
		}
	}

	usePrivateRegistry := das.RegistryUsername != "" || das.RegistryTokenEnv != ""
	if !usePrivateRegistry {
		err := asker.AskOne(&survey.Confirm{
			Message: PrivateRegistryQuestion,
			Default: false,
		}, &usePrivateRegistry)
		if errors.Is(err, terminal.InterruptErr) {
			return das, ErrStopInit
		} else if err != nil {
			return das, err
		}
	}

	if usePrivateRegistry {
		regQs := []*survey.Question{}
		if das.RegistryUsername == "" {
			regQs = append(regQs, textQuestion("RegistryUsername", "Enter the registry username:", true))
		}

		if das.RegistryTokenEnv == "" {
			regQs = append(regQs, &survey.Question{
				Name: "RegistryTokenEnv",
				Prompt: &survey.Input{
					Message: "Enter the .env secret variable name for the registry token:",
					Default: "REGISTRY_TOKEN",
				},
				Validate: survey.Required,
			})
		}

		if len(regQs) > 0 {
			if err := asker.Ask(regQs, &das); errors.Is(err, terminal.InterruptErr) {
				return das, ErrStopInit
			} else if err != nil {
				return das, err
			}
		}
	}

	return das, nil
}

func imageQuestion() *survey.Question {
	q := &survey.Question{
		Name:   "Image",
		Prompt: &survey.Input{Message: "Enter the Docker image reference (e.g. ghcr.io/acme/my-app:1.0.0):"},
	}

	q.Validate = func(ans interface{}) error {
		if err := survey.Required(ans); err != nil {
			return err
		}

		s, ok := ans.(string)
		if !ok || strings.TrimSpace(s) == "" || strings.ContainsAny(strings.TrimSpace(s), " \t\r\n") {
			return manifest.ErrDockerImageInvalid
		}

		return nil
	}

	return q
}

func portQuestion() *survey.Question {
	q := &survey.Question{
		Name:   "Port",
		Prompt: &survey.Input{Message: "Select the port number of your app", Default: "8000"},
	}

	q.Validate = func(ans interface{}) error {
		s, ok := ans.(string)
		if !ok {
			return ErrPortInvalidValue
		}

		_, err := strconv.ParseUint(s, 10, 64)
		if err != nil {
			return ErrPortMustBeNumber
		}

		return nil
	}

	return q
}
