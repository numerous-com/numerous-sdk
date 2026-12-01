package app

import (
	"context"
	"testing"

	"numerous.com/cli/internal/test"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/mock"
)

func TestAppDelete(t *testing.T) {
	t.Run("given access denied then it returns access denied error", func(t *testing.T) {
		doer := test.MockDoer{}
		c := test.CreateTestGQLClient(t, &doer)
		s := New(c, nil, nil)

		respBody := `
			{
				"errors": [{
					"message": "access denied",
					"location": [{"line": 1, "column": 1}],
					"path": ["app"]
				}]
			}
		`
		resp := test.JSONResponse(respBody)
		doer.On("Do", mock.Anything).Return(resp, nil)

		input := DeleteAppInput{
			OrganizationSlug: "organization-slug",
			AppSlug:          "app-slug",
		}
		err := s.Delete(context.TODO(), input)

		assert.ErrorIs(t, err, ErrAccessDenied)
	})

	t.Run("given app not found then it returns app not found error", func(t *testing.T) {
		doer := test.MockDoer{}
		c := test.CreateTestGQLClient(t, &doer)
		s := New(c, nil, nil)

		respBody := `
			{
				"errors": [{
					"message": "app not found",
					"location": [{"line": 1, "column": 1}],
					"path": ["app"]
				}]
			}
		`
		resp := test.JSONResponse(respBody)
		doer.On("Do", mock.Anything).Return(resp, nil)

		input := DeleteAppInput{
			OrganizationSlug: "organization-slug",
			AppSlug:          "app-slug",
		}
		err := s.Delete(context.TODO(), input)

		assert.ErrorIs(t, err, ErrAppNotFound)
	})

	t.Run("given graphql error then it returns given graphql error", func(t *testing.T) {
		doer := test.MockDoer{}
		c := test.CreateTestGQLClient(t, &doer)
		s := New(c, nil, nil)

		respBody := `
			{
				"errors": [{
					"message": "expected error message",
					"location": [{"line": 1, "column": 1}],
					"path": ["app"]
				}]
			}
		`
		resp := test.JSONResponse(respBody)
		doer.On("Do", mock.Anything).Return(resp, nil)

		input := DeleteAppInput{
			OrganizationSlug: "organization-slug",
			AppSlug:          "app-slug",
		}
		err := s.Delete(context.TODO(), input)

		assert.ErrorContains(t, err, "expected error message")
	})

	t.Run("given successful response it returns no error", func(t *testing.T) {
		doer := test.MockDoer{}
		c := test.CreateTestGQLClient(t, &doer)
		s := New(c, nil, nil)

		respBody := `
			{
				"data": {
					"appDelete": {
						"__typename": "AppDeleted"
					}
				}
			}
		`
		resp := test.JSONResponse(respBody)
		doer.On("Do", mock.Anything).Return(resp, nil)

		input := DeleteAppInput{
			OrganizationSlug: "organization-slug",
			AppSlug:          "app-slug",
		}
		err := s.Delete(context.TODO(), input)

		assert.NoError(t, err)
	})

	t.Run("given app has active subscriptions then it returns error with counts", func(t *testing.T) {
		doer := test.MockDoer{}
		c := test.CreateTestGQLClient(t, &doer)
		s := New(c, nil, nil)

		respBody := `
			{
				"data": {
					"appDelete": {
						"__typename": "AppHasActiveSubscriptions",
						"activeSubscriptionsCount": 1,
						"activeSubscriptionOffersCount": 2,
						"activeStandingOffersCount": 3
					}
				}
			}
		`
		resp := test.JSONResponse(respBody)
		doer.On("Do", mock.Anything).Return(resp, nil)

		input := DeleteAppInput{
			OrganizationSlug: "organization-slug",
			AppSlug:          "app-slug",
		}
		err := s.Delete(context.TODO(), input)

		var activeSubsErr *AppHasActiveSubscriptionsError
		if assert.ErrorAs(t, err, &activeSubsErr) {
			assert.Equal(t, &AppHasActiveSubscriptionsError{
				ActiveSubscriptionsCount:      1,
				ActiveSubscriptionOffersCount: 2,
				ActiveStandingOffersCount:     3,
			}, activeSubsErr)
		}
	})

	t.Run("given unexpected result type then it returns unexpected type error", func(t *testing.T) {
		doer := test.MockDoer{}
		c := test.CreateTestGQLClient(t, &doer)
		s := New(c, nil, nil)

		respBody := `
			{
				"data": {
					"appDelete": {
						"__typename": "SomeFutureResult"
					}
				}
			}
		`
		resp := test.JSONResponse(respBody)
		doer.On("Do", mock.Anything).Return(resp, nil)

		input := DeleteAppInput{
			OrganizationSlug: "organization-slug",
			AppSlug:          "app-slug",
		}
		err := s.Delete(context.TODO(), input)

		assert.ErrorIs(t, err, ErrUnexpectedType)
	})
}
