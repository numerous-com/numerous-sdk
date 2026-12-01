package root

import (
	"testing"

	"numerous.com/cli/cmd/task"

	"github.com/spf13/cobra"
	"github.com/stretchr/testify/assert"
)

func TestCommandRequiresAuthentication(t *testing.T) {
	t.Run("every task command requires authentication", func(t *testing.T) {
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

		check(task.Cmd)

		assert.Positive(t, checked)
	})

	t.Run("login does not require authentication", func(t *testing.T) {
		assert.False(t, commandRequiresAuthentication("numerous login"))
	})
}
