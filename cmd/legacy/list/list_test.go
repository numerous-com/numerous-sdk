package list

import (
	"strconv"
	"strings"
	"testing"
	"time"

	"numerous.com/cli/internal/gql/app"
	"numerous.com/cli/internal/test"

	"github.com/stretchr/testify/assert"
)

func TestList(t *testing.T) {
	t.Run("Can list apps", func(t *testing.T) {
		appsAsStrings := []string{}
		for i := 0; i < 3; i++ {
			id := strconv.Itoa(i)
			app := app.App{
				ID:        id,
				SharedURL: "https://test.com/shared/some-hash-" + id,
				PublicURL: "https://test.com/public/other-hash-" + id,
				Name:      "Name " + id,
				CreatedAt: time.Date(2024, 1, 1, 0, 0, 0, 0, time.UTC),
			}
			appsAsStrings = append(appsAsStrings, test.AppToResponse(app))
		}

		response := `{
			"data": {
				"tools": [` + strings.Join(appsAsStrings, ", ") + `]
			}
		}`
		c, transportMock := test.CreateMockGQLClient(response)

		err := list(c)

		assert.NoError(t, err)
		transportMock.AssertExpectations(t)
	})

	t.Run("returns empty if url is empty", func(t *testing.T) {
		assert.Empty(t, getPublicEmoji(""))
	})

	t.Run("returns checkmark if url is not empty", func(t *testing.T) {
		assert.Equal(t, "✅", getPublicEmoji("https://test.com/public/id"))
	})
}
