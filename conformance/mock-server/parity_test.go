//go:build conformance

package main

import (
	"testing"

	"github.com/stretchr/testify/assert"
)

// pythonOnlyOperations lists GraphQL operations intentionally present only in
// python/queries.gql (with a short reason or tracking issue), so Python PRs can
// opt out explicitly instead of blocking on a same-PR Julia port.
var pythonOnlyOperations = map[string]string{
	"CollectionFileMetadata":    "Python FileReference Range/metadata helpers (numerous-sdk#96); Julia port tracked separately",
	"CollectionFileDownloadURL": "Python FileReference download_filename helper (numerous-sdk#96); Julia port tracked separately",
}

func TestCrossSDKOperationParity(t *testing.T) {
	root := repoRoot(t)
	_, pyOps := loadPythonOperations(t, root)
	_, jlOps := loadJuliaOperations(t, root)

	for opName := range pyOps {
		if _, allowed := pythonOnlyOperations[opName]; allowed {
			continue
		}
		assert.True(
			t,
			jlOps[opName],
			"Julia SDK is missing canonical GraphQL operation %q from python/queries.gql (port it to julia/src/queries.jl or add an explicit entry to pythonOnlyOperations)",
			opName,
		)
	}
}
