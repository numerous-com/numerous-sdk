package app

import (
	"time"

	"github.com/hasura/go-graphql-client"
	"github.com/hasura/go-graphql-client/pkg/jsonutil"
)

type WorkloadLogEntry struct {
	Timestamp time.Time
	Text      string
}

type TaskInstanceLogsInput struct {
	InstanceID string
	Tail       *int
	Follow     bool
}

type TaskInstanceLogsSubscription struct {
	TaskInstanceLogs WorkloadLogEntry `graphql:"taskInstanceLogs(input: {taskInstanceID: $taskInstanceID, tail: $tail, follow: $follow})"`
}

func (s *Service) TaskInstanceLogs(input TaskInstanceLogsInput) (chan WorkloadLogEntry, chan error, error) {
	ch := make(chan WorkloadLogEntry)

	var handlerError error
	handler := func(message []byte, err error) error {
		if err != nil {
			handlerError = convertErrors(err)
			return graphql.ErrSubscriptionStopped
		}

		var value TaskInstanceLogsSubscription

		err = jsonutil.UnmarshalGraphQL(message, &value)
		if err != nil {
			handlerError = err
			return graphql.ErrSubscriptionStopped
		}

		ch <- value.TaskInstanceLogs

		return nil
	}

	vars := make(map[string]any)
	vars["taskInstanceID"] = graphql.ID(input.InstanceID)
	vars["tail"] = input.Tail
	vars["follow"] = input.Follow

	_, err := s.subscription.Subscribe(&TaskInstanceLogsSubscription{}, vars, handler, graphql.OperationName("CLITaskInstanceLogs"))
	if err != nil {
		return nil, nil, err
	}

	// errCh is closed before ch, so receivers can read it once ch is closed.
	errCh := make(chan error, 1)
	go func() {
		defer close(ch)
		defer close(errCh)

		err := s.subscription.Run()
		if handlerError != nil {
			errCh <- handlerError
		} else if err != nil {
			errCh <- err
		}
	}()

	return ch, errCh, nil
}
