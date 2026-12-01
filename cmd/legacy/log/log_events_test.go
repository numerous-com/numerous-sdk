package log

import (
	"bytes"
	"errors"
	"testing"

	"numerous.com/cli/internal/test"

	"github.com/stretchr/testify/assert"
)

func TestLogsSubscription(t *testing.T) {
	t.Run("prints log entries", func(t *testing.T) {
		clientCh := make(chan test.SubMessage, 2)
		c := test.CreateTestSubscriptionClient(t, clientCh)
		out := &bytes.Buffer{}

		clientCh <- test.SubMessage{Msg: `{"logs": {"time": "2024-11-11T11:11:11Z", "message": "message 1"}}`}
		clientCh <- test.SubMessage{Msg: `{"logs": {"time": "2024-11-11T11:11:22Z", "message": "message 2"}}`}
		close(clientCh)

		err := logsSubscription(c, out, "app-id", false, true)

		assert.NoError(t, err)
		assert.Equal(t, "message 1\nmessage 2\n", out.String())
	})

	t.Run("given subscription error then it returns the error", func(t *testing.T) {
		clientCh := make(chan test.SubMessage, 1)
		c := test.CreateTestSubscriptionClient(t, clientCh)
		testErr := errors.New("access denied")

		clientCh <- test.SubMessage{Err: testErr}
		close(clientCh)

		err := logsSubscription(c, &bytes.Buffer{}, "app-id", false, true)

		assert.ErrorIs(t, err, testErr)
	})

	t.Run("given malformed message then it returns the error", func(t *testing.T) {
		clientCh := make(chan test.SubMessage, 1)
		c := test.CreateTestSubscriptionClient(t, clientCh)

		clientCh <- test.SubMessage{Msg: `{"logs": "not an object"}`}
		close(clientCh)

		err := logsSubscription(c, &bytes.Buffer{}, "app-id", false, true)

		assert.Error(t, err)
	})
}
