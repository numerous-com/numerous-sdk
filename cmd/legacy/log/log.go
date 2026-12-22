package log

import (
	"os"

	"numerous.com/cli/cmd/errorhandling"
	"numerous.com/cli/internal/dir"
	"numerous.com/cli/internal/output"

	"github.com/spf13/cobra"
)

var timestamps = false

var LogCmd = &cobra.Command{
	Use:   "log",
	Short: "Display running application logs (login required)",
	Long:  `This command initiates the logging process, providing last hour of application logs for monitoring and troubleshooting purposes.`,
	Args:  cobra.MaximumNArgs(1),
	RunE: func(cmd *cobra.Command, args []string) error {
		err := log(args)
		return errorhandling.ErrorAlreadyPrinted(err)
	},
}

func log(args []string) error {
	appDir, err := os.Getwd()
	if err != nil {
		output.PrintUnknownError(err)
		return err
	}

	if len(args) > 0 {
		appDir = args[0]
	}

	if err := os.Chdir(appDir); err != nil {
		output.PrintUnknownError(err)
		return err
	}

	appID, err := dir.ReadAppID(appDir)
	if err != nil {
		dir.PrintReadAppIDErrors(err, appID)
		return err
	}

	err = getLogs(appID, timestamps)
	if err != nil {
		output.PrintUnknownError(err)
		return err
	}

	return nil
}

func init() {
	LogCmd.Flags().BoolVarP(&timestamps, "timestamps", "t", false, "Show timestamps for log entries.")
}
