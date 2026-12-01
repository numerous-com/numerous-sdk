package app

import (
	"context"
	"fmt"

	"github.com/hasura/go-graphql-client"
)

const deleteMutation string = `
	mutation CLIAppDelete($orgSlug: String!, $appSlug: String!) {
		appDelete(input: {organizationSlug: $orgSlug, appSlug: $appSlug}) {
			__typename
			... on AppHasActiveSubscriptions {
				activeSubscriptionsCount
				activeSubscriptionOffersCount
				activeStandingOffersCount
			}
		}
	}
`

type deleteAppResponse struct {
	AppDelete struct {
		Typename                  string `graphql:"__typename"`
		AppHasActiveSubscriptions struct {
			ActiveSubscriptionsCount      int
			ActiveSubscriptionOffersCount int
			ActiveStandingOffersCount     int
		} `graphql:"... on AppHasActiveSubscriptions"`
	}
}

type DeleteAppInput struct {
	OrganizationSlug string
	AppSlug          string
}

type AppHasActiveSubscriptionsError struct {
	ActiveSubscriptionsCount      int
	ActiveSubscriptionOffersCount int
	ActiveStandingOffersCount     int
}

func (e *AppHasActiveSubscriptionsError) Error() string {
	return fmt.Sprintf(
		"app has %d active subscriptions, %d subscription offers and %d standing offers",
		e.ActiveSubscriptionsCount, e.ActiveSubscriptionOffersCount, e.ActiveStandingOffersCount,
	)
}

func (s *Service) Delete(ctx context.Context, input DeleteAppInput) error {
	resp := deleteAppResponse{}
	vars := map[string]any{"orgSlug": input.OrganizationSlug, "appSlug": input.AppSlug}

	err := s.client.Exec(ctx, deleteMutation, &resp, vars, graphql.OperationName("CLIAppDelete"))
	if err != nil {
		return convertErrors(err)
	}

	switch resp.AppDelete.Typename {
	case "AppDeleted":
		return nil
	case "AppHasActiveSubscriptions":
		active := resp.AppDelete.AppHasActiveSubscriptions
		return &AppHasActiveSubscriptionsError{
			ActiveSubscriptionsCount:      active.ActiveSubscriptionsCount,
			ActiveSubscriptionOffersCount: active.ActiveSubscriptionOffersCount,
			ActiveStandingOffersCount:     active.ActiveStandingOffersCount,
		}
	default:
		return fmt.Errorf("%w: %q", ErrUnexpectedType, resp.AppDelete.Typename)
	}
}
