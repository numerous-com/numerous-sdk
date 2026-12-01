package logs

import (
	"numerous.com/cli/internal/app"
	"numerous.com/cli/internal/appident"

	"github.com/stretchr/testify/mock"
)

var _ appService = &AppServiceMock{}

type AppServiceMock struct {
	mock.Mock
}

// AppDeployLogs implements AppService.
func (m *AppServiceMock) AppDeployLogs(ai appident.AppIdentifier, tail *int, follow bool) (chan app.AppDeployLogEntry, chan error, error) {
	args := m.Called(ai, tail, follow)
	return args.Get(0).(chan app.AppDeployLogEntry), args.Get(1).(chan error), args.Error(2) // nolint:mnd
}
