package app

import (
	"numerous.com/cli/internal/appident"

	"github.com/hasura/go-graphql-client"
	"github.com/hasura/go-graphql-client/pkg/jsonutil"
)

type AppDeployLogsSubscription struct {
	AppDeployLogs AppDeployLogEntry `graphql:"appDeployLogs(input: {organizationSlug: $orgSlug, appSlug: $appSlug, tail: $tail, follow: $follow})"`
}

func (s *Service) AppDeployLogs(ai appident.AppIdentifier, tail *int, follow bool) (chan AppDeployLogEntry, chan error, error) {
	ch := make(chan AppDeployLogEntry)

	var handlerError error
	handler := func(message []byte, err error) error {
		if err != nil {
			handlerError = convertErrors(err)
			return graphql.ErrSubscriptionStopped
		}

		var value AppDeployLogsSubscription

		err = jsonutil.UnmarshalGraphQL(message, &value)
		if err != nil {
			handlerError = err
			return graphql.ErrSubscriptionStopped
		}

		ch <- value.AppDeployLogs

		return nil
	}

	vars := make(map[string]any)
	vars["orgSlug"] = ai.OrganizationSlug
	vars["appSlug"] = ai.AppSlug
	vars["tail"] = tail
	vars["follow"] = follow

	_, err := s.subscription.Subscribe(&AppDeployLogsSubscription{}, vars, handler, graphql.OperationName("CLIAppDeployLogs"))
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
