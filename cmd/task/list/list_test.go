package list

import (
	"testing"

	"github.com/stretchr/testify/assert"
)

func TestFormatTaskCommand(t *testing.T) {
	t.Run("returns joined command when non-empty", func(t *testing.T) {
		assert.Equal(t, "julia --project=. simulate.jl", formatTaskCommand([]string{"julia", "--project=.", "simulate.jl"}))
	})

	t.Run("returns image default placeholder when command is empty", func(t *testing.T) {
		assert.Equal(t, "(image default)", formatTaskCommand(nil))
		assert.Equal(t, "(image default)", formatTaskCommand([]string{}))
	})
}
