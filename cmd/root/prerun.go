package root

import (
	"errors"
	"net/http"
	"os"

	"numerous.com/cli/cmd/errorhandling"
	cmdversion "numerous.com/cli/cmd/version"
	"numerous.com/cli/internal/auth"
	"numerous.com/cli/internal/gql"
	"numerous.com/cli/internal/output"
	"numerous.com/cli/internal/version"

	"github.com/spf13/cobra"
)

var (
	ErrNotAuthorized       = errors.New("not authorized")
	ErrIncompatibleVersion = errors.New("incompatible version")
)

func prerun(cmd *cobra.Command, args []string) error {
	output.NotifyFeedbackMaybe()

	if !cmdversion.Check(version.NewService(gql.NewClient())) {
		return errorhandling.ErrorAlreadyPrinted(ErrIncompatibleVersion)
	}

	if !commandRequiresAuthentication(cmd.CommandPath()) {
		return nil
	}

	if os.Getenv("NUMEROUS_ACCESS_TOKEN") != "" {
		return nil
	}

	user := auth.NumerousTenantAuthenticator.GetLoggedInUserFromKeyring()
	if user.CheckAuthenticationStatus() == auth.ErrUserNotLoggedIn {
		output.PrintErrorLoginForCommand(cmd)
		return ErrNotAuthorized
	}

	if err := user.RefreshAccessToken(http.DefaultClient, auth.NumerousTenantAuthenticator); err != nil {
		return err
	}

	return nil
}

func commandRequiresAuthentication(invokedCommandName string) bool {
	commandsWithAuthRequired := []string{
		"numerous legacy init",
		"numerous legacy list",
		"numerous legacy push",
		"numerous legacy log",
		"numerous legacy delete",
		"numerous legacy publish",
		"numerous legacy unpublish",
		"numerous organization create",
		"numerous organization list",
		"numerous deploy",
		"numerous delete",
		"numerous download",
		"numerous logs",
		"numerous token create",
		"numerous token list",
		"numerous token revoke",
		"numerous app list",
		"numerous app share",
		"numerous app unshare",
		"numerous status",
		"numerous task list",
		"numerous task instances",
		"numerous task instance create",
		"numerous task instance get",
		"numerous task instance logs",
		"numerous task instance stop",
	}

	for _, cmd := range commandsWithAuthRequired {
		if cmd == invokedCommandName {
			return true
		}
	}

	return false
}

func dummyLegacyCmd(cmd string) *cobra.Command {
	return &cobra.Command{
		Hidden: true,
		Use:    cmd,
		Run: func(*cobra.Command, []string) {
			output.NotifyCmdMoved("numerous "+cmd, "numerous legacy "+cmd)
		},
	}
}
