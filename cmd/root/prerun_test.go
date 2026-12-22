package root

import (
	"testing"

	"numerous.com/cli/cmd/legacy"
	"numerous.com/cli/cmd/task"

	"github.com/spf13/cobra"
	"github.com/stretchr/testify/assert"
)

func TestCommandRequiresAuthentication(t *testing.T) {
	assertEveryRunnableRequiresAuthentication := func(t *testing.T, root *cobra.Command) {
		t.Helper()

		checked := 0
		var check func(c *cobra.Command)
		check = func(c *cobra.Command) {
			if c.Runnable() {
				assert.True(t, commandRequiresAuthentication(c.CommandPath()), c.CommandPath())
				checked++
			}
			for _, sub := range c.Commands() {
				check(sub)
			}
		}

		check(root)

		assert.Positive(t, checked)
	}

	t.Run("every task command requires authentication", func(t *testing.T) {
		assertEveryRunnableRequiresAuthentication(t, task.Cmd)
	})

	t.Run("every legacy command requires authentication", func(t *testing.T) {
		assertEveryRunnableRequiresAuthentication(t, legacy.Cmd)
	})

	t.Run("login does not require authentication", func(t *testing.T) {
		assert.False(t, commandRequiresAuthentication("numerous login"))
	})
}
