package app

import (
	"encoding/base64"
	"strings"
	"unicode/utf8"
)

func FormatTaskCommand(command []string) string {
	if len(command) == 0 {
		return "(image default)"
	}

	return strings.Join(command, " ")
}

func DecodeTaskDataForDisplay(base64Input *string) string {
	if base64Input == nil {
		return "(none)"
	}

	decoded, err := base64.StdEncoding.DecodeString(*base64Input)
	if err != nil {
		return "(base64) " + *base64Input
	}

	if !utf8.Valid(decoded) {
		return "(binary data)"
	}

	return string(decoded)
}
