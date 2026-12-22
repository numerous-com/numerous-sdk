package list

import (
	"fmt"

	"numerous.com/cli/cmd/errorhandling"
	"numerous.com/cli/internal/gql"
	"numerous.com/cli/internal/gql/app"
	"numerous.com/cli/internal/output"

	"git.sr.ht/~emersion/gqlclient"
	"github.com/spf13/cobra"
)

var ListCmd = &cobra.Command{
	Use:   "list",
	Short: "List all your apps (login required)",
	RunE: func(cmd *cobra.Command, args []string) error {
		err := list(gql.GetClient())
		return errorhandling.ErrorAlreadyPrinted(err)
	},
}

func list(c *gqlclient.Client) error {
	apps, err := app.QueryList(c)
	if err != nil {
		output.PrintUnknownError(err)
		return err
	}

	fmt.Println(setupTable(apps))

	return nil
}
