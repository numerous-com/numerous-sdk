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
	"CollectionFileMetadata":           "Python FileReference Range/metadata helpers (numerous-sdk#96); Julia port tracked separately",
	"CollectionFileDownloadURL":        "Python FileReference download_filename helper (numerous-sdk#96); Julia port tracked separately",
	"CollectionDocumentPatch":          "Python DocumentReference.patch() ergonomics (numerous-sdk#97); Julia port tracked separately",
	"CollectionDocumentProjected":      "Python DocumentReference.get(fields/exclude_fields) ergonomics (numerous-sdk#97); Julia port tracked separately",
	"CollectionDocumentTimestamps":     "Python DocumentReference created_at/updated_at ergonomics (numerous-sdk#97); Julia port tracked separately",
	"CollectionDocumentsQuery":         "Python CollectionReference.documents() ordering/keys/tags ergonomics (numerous-sdk#97); Julia port tracked separately",
	"CollectionDocumentsQueryWithData": "Python CollectionReference.documents(include_data/projection) ergonomics (numerous-sdk#97); Julia port tracked separately",
	"CollectionDocumentsQueryWithTags": "Python CollectionReference.documents(include_tags/ordering/keys/tags) ergonomics (numerous-sdk#97); Julia port tracked separately",
	"CollectionFileByKey":              "Python read-only file lookup for CollectionZarrStore (numerous#121); Julia port tracked separately",
	"CollectionFilesByKeyPrefix":       "Python prefix listing for CollectionZarrStore (numerous#121); Julia port tracked separately",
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
