package manifest

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"

	"github.com/BurntSushi/toml"
)

const ManifestFileName string = "numerous.toml"

var (
	ErrDockerImageWithDockerfile  = errors.New("[docker] `image` cannot be combined with `dockerfile` or `context`")
	ErrDockerImageWithPython      = errors.New("[docker] `image` cannot be combined with a [python] section")
	ErrDockerImageInvalid         = errors.New("[docker] `image` is not a valid image reference")
	ErrDockerRegistryWithoutImage = errors.New("[docker.registry] is only used with [docker] `image`")
	ErrDockerRegistryIncomplete   = errors.New("[docker.registry] needs both `username` and `token_env`")
)

type Manifest struct {
	App
	Python     *Python     `toml:"python,omitempty" json:"python,omitempty"`
	Docker     *Docker     `toml:"docker,omitempty" json:"docker,omitempty"`
	Deployment *Deployment `toml:"deploy,omitempty" json:"deploy,omitempty"`
	MCP        *MCP        `toml:"mcp,omitempty" json:"mcp,omitempty"`
}

type MCP struct {
	Enabled bool   `toml:"enabled" json:"enabled"`
	Path    string `toml:"path,omitempty" json:"path,omitempty"`
}

type Docker struct {
	Dockerfile string    `toml:"dockerfile,omitempty" json:"dockerfile,omitempty"`
	Context    string    `toml:"context,omitempty" json:"context,omitempty"`
	Image      string    `toml:"image,omitempty" json:"image,omitempty"`
	Registry   *Registry `toml:"registry,omitempty" json:"registry,omitempty"`
}

type Registry struct {
	Username string `toml:"username" json:"username"`
	TokenEnv string `toml:"token_env" json:"token_env"`
}

func (d *Docker) IsPrebuilt() bool {
	return d != nil && d.Image != ""
}

func (m *Manifest) ValidateDocker() error {
	d := m.Docker
	if d == nil {
		return nil
	}

	if !d.IsPrebuilt() {
		if d.Registry != nil {
			return ErrDockerRegistryWithoutImage
		}

		return nil
	}

	var errs []error
	if d.Dockerfile != "" || d.Context != "" {
		errs = append(errs, ErrDockerImageWithDockerfile)
	}

	if m.Python != nil {
		errs = append(errs, ErrDockerImageWithPython)
	}

	if strings.TrimSpace(d.Image) == "" || strings.ContainsAny(d.Image, " \t\r\n") {
		errs = append(errs, ErrDockerImageInvalid)
	}

	if r := d.Registry; r != nil && (strings.TrimSpace(r.Username) == "" || strings.TrimSpace(r.TokenEnv) == "") {
		errs = append(errs, ErrDockerRegistryIncomplete)
	}

	return errors.Join(errs...)
}

type Python struct {
	Library          Library `toml:"library" json:"library"`
	Version          string  `toml:"version" json:"version"`
	AppFile          string  `toml:"app_file" json:"app_file"`
	RequirementsFile string  `toml:"requirements_file" json:"requirements_file"`
}

type App struct {
	Name        string   `toml:"name" json:"name"`
	Description string   `toml:"description" json:"description"`
	CoverImage  string   `toml:"cover_image" json:"cover_image"`
	Exclude     []string `toml:"exclude" json:"exclude"`
	Port        uint     `toml:"port" json:"port"`
	Size        *string  `toml:"size,omitempty" json:"size,omitempty"`
}

type Deployment struct {
	OrganizationSlug string `toml:"organization" json:"organization"`
	AppSlug          string `toml:"app" json:"app"`
}

func load(filePath string) (*Manifest, error) {
	var m Manifest

	_, err := toml.DecodeFile(filePath, &m)
	if err != nil {
		return nil, err
	}

	return &m, nil
}

func Load(filePath string) (*Manifest, error) {
	m, err := load(filePath)
	if err == nil {
		return m, nil
	}

	v1, v1Err := loadV1(filePath)
	if v1Err == nil {
		m := v1.ToManifest()
		return &m, nil
	}

	v0, v0Err := loadV0(filePath)
	if v0Err == nil {
		return v0.ToManifest()
	}

	return nil, err
}

func NewApp(name, desc string, port uint) App {
	return App{
		Name:        name,
		Description: desc,
		CoverImage:  "app_cover.jpg",
		Exclude:     []string{"*venv", "venv*", ".git", ".env"},
		Port:        port,
	}
}

func ManifestExistsInCurrentDir() (bool, error) {
	return ManifestExists(".")
}

func ManifestExists(appDir string) (bool, error) {
	manifestPath := filepath.Join(appDir, ManifestFileName)
	_, err := os.Stat(manifestPath)
	exists := !errors.Is(err, os.ErrNotExist)

	return exists, err
}

func (m *Manifest) ToTOML() (string, error) {
	buf := new(bytes.Buffer)
	err := toml.NewEncoder(buf).Encode(m)

	return buf.String(), err
}

func (m *Manifest) ToJSON() (string, error) {
	manifest, err := json.Marshal(m)

	return string(manifest), err
}
