package app

import (
	"errors"
	"sync"
	"testing"
	"time"

	"numerous.com/cli/internal/appident"
	"numerous.com/cli/internal/test"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestAppDeployLogs(t *testing.T) {
	clientCh := make(chan test.SubMessage, 10)
	c := test.CreateTestSubscriptionClient(t, clientCh)
	s := New(nil, c, nil)

	tail := 100
	ch, errCh, err := s.AppDeployLogs(appident.AppIdentifier{OrganizationSlug: "organization-slug", AppSlug: "app-slug"}, &tail, true)

	wg := &sync.WaitGroup{}
	wg.Add(1)
	actual := []AppDeployLogEntry{}
	go func() {
		defer wg.Done()

		for {
			select {
			case <-time.After(time.Second):
				return
			case e, ok := <-ch:
				if !ok {
					return
				}
				actual = append(actual, e)
			}
		}
	}()
	clientCh <- test.SubMessage{Msg: `{"appDeployLogs": {"timestamp": "2024-11-11T11:11:11Z", "text": "message 1"}}`}
	clientCh <- test.SubMessage{Msg: `{"appDeployLogs": {"timestamp": "2024-11-11T11:11:22Z", "text": "message 2"}}`}
	clientCh <- test.SubMessage{Msg: `{"appDeployLogs": {"timestamp": "2024-11-11T11:11:33Z", "text": "message 3"}}`}
	close(clientCh)
	wg.Wait()

	expected := []AppDeployLogEntry{
		{Timestamp: time.Date(2024, time.November, 11, 11, 11, 11, 0, time.UTC), Text: "message 1"},
		{Timestamp: time.Date(2024, time.November, 11, 11, 11, 22, 0, time.UTC), Text: "message 2"},
		{Timestamp: time.Date(2024, time.November, 11, 11, 11, 33, 0, time.UTC), Text: "message 3"},
	}
	if assert.NoError(t, err) {
		assert.Equal(t, expected, actual)
		assert.NoError(t, <-errCh)
	}
}

func TestAppDeployLogsSubscriptionError(t *testing.T) {
	t.Run("given access denied then it closes entries and returns access denied error", func(t *testing.T) {
		clientCh := make(chan test.SubMessage, 1)
		c := test.CreateTestSubscriptionClient(t, clientCh)
		s := New(nil, c, nil)

		tail := 10
		ch, errCh, err := s.AppDeployLogs(appident.AppIdentifier{OrganizationSlug: "organization-slug", AppSlug: "app-slug"}, &tail, true)
		require.NoError(t, err)

		clientCh <- test.SubMessage{Err: errors.New("access denied")}
		close(clientCh)

		_, ok := <-ch
		assert.False(t, ok, "expected entry channel to be closed")
		assert.ErrorIs(t, <-errCh, ErrAccessDenied)
	})

	t.Run("given malformed message then it closes entries and returns the error", func(t *testing.T) {
		clientCh := make(chan test.SubMessage, 1)
		c := test.CreateTestSubscriptionClient(t, clientCh)
		s := New(nil, c, nil)

		tail := 10
		ch, errCh, err := s.AppDeployLogs(appident.AppIdentifier{OrganizationSlug: "organization-slug", AppSlug: "app-slug"}, &tail, true)
		require.NoError(t, err)

		clientCh <- test.SubMessage{Msg: `{"appDeployLogs": "not an object"}`}
		close(clientCh)

		_, ok := <-ch
		assert.False(t, ok, "expected entry channel to be closed")
		assert.Error(t, <-errCh)
	})
}
