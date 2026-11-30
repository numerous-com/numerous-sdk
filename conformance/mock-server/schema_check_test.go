package main

import (
	"bytes"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"

	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"github.com/vektah/gqlparser/v2/ast"
	"github.com/vektah/gqlparser/v2/parser"
	"github.com/vektah/gqlparser/v2/validator"
)

func repoRoot(t *testing.T) string {
	t.Helper()

	_, file, _, ok := runtime.Caller(0)
	require.True(t, ok)

	return filepath.Clean(filepath.Join(filepath.Dir(file), "..", ".."))
}

// extractJuliaQueries extracts all `const GQL_* = """..."""` operation strings from julia/src/queries.jl.
func extractJuliaQueries(t *testing.T, source string) map[string]string {
	t.Helper()

	re := regexp.MustCompile(`(?s)const (GQL_[A-Z0-9_]+) = """\n(.*?)\n"""`)
	matches := re.FindAllStringSubmatch(source, -1)
	require.NotEmpty(t, matches, "expected GQL_* constants in julia/src/queries.jl")

	result := make(map[string]string, len(matches))
	for _, m := range matches {
		// Unescape Julia string literal `\$` -> `$`
		result[m[1]] = strings.ReplaceAll(m[2], `\$`, `$`)
	}

	return result
}

func TestAllSDKQueriesValidateAgainstSharedSchema(t *testing.T) {
	root := repoRoot(t)
	schema, err := loadSchemaFile(filepath.Join(root, "shared", "schema.gql"))
	require.NoError(t, err)

	// 1. Validate python/queries.gql against shared/schema.gql
	pyRaw, err := os.ReadFile(filepath.Join(root, "python", "queries.gql"))
	require.NoError(t, err)

	pyDoc, parseErr := parser.ParseQuery(&ast.Source{Name: "python/queries.gql", Input: string(pyRaw)})
	if parseErr != nil {
		require.NoError(t, parseErr, "python/queries.gql parse error")
	}

	pyErrs := validator.Validate(schema, pyDoc)
	require.Empty(t, pyErrs, "python/queries.gql failed schema validation: %v", pyErrs)

	pyOps := make(map[string]bool, len(pyDoc.Operations))
	for _, op := range pyDoc.Operations {
		require.NotEmpty(t, op.Name, "every Python GraphQL operation must be named")
		require.False(t, pyOps[op.Name], "duplicate Python operation name: %s", op.Name)
		pyOps[op.Name] = true
	}

	// 2. Validate julia/src/queries.jl against shared/schema.gql
	jlRaw, err := os.ReadFile(filepath.Join(root, "julia", "src", "queries.jl"))
	require.NoError(t, err)

	jlQueries := extractJuliaQueries(t, string(jlRaw))

	// Operations targeting platform PR #55 extensions not yet in shared/schema.gql on main.
	pendingPlatformExtensions := map[string]bool{
		"GQL_COLLECTION_DELETE":             true,
		"GQL_TASK_INSTANCE_LOGS_WITH_AFTER": true,
	}

	jlOps := make(map[string]bool)
	for constName, queryStr := range jlQueries {
		doc, jlParseErr := parser.ParseQuery(&ast.Source{Name: constName, Input: queryStr})
		if jlParseErr != nil {
			require.NoError(t, jlParseErr, "julia query %s failed to parse", constName)
		}
		require.Len(t, doc.Operations, 1, "julia constant %s must define exactly one operation", constName)

		opName := doc.Operations[0].Name
		require.NotEmpty(t, opName, "julia constant %s must have an explicit operation name", constName)
		jlOps[opName] = true

		if pendingPlatformExtensions[constName] {
			continue
		}

		errs := validator.Validate(schema, doc)
		require.Empty(t, errs, "julia query %s (%s) failed schema validation: %v", constName, opName, errs)
	}

	// 3. Mechanical parity check: every operation in python/queries.gql MUST exist in Julia SDK.
	for opName := range pyOps {
		assert.True(t, jlOps[opName], "Julia SDK is missing canonical GraphQL operation %q from python/queries.gql", opName)
	}
}

func TestConformanceMockServerValidatesAndServes(t *testing.T) {
	root := repoRoot(t)
	schema, err := loadSchemaFile(filepath.Join(root, "shared", "schema.gql"))
	require.NoError(t, err)

	var srv *conformanceServer
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		srv.handler().ServeHTTP(w, r)
	}))
	defer ts.Close()
	srv = newConformanceServer(schema, ts.URL)

	t.Run("rejects missing bearer token", func(t *testing.T) {
		resp, reqErr := http.Post(ts.URL+"/query", "application/json", strings.NewReader(`{}`))
		require.NoError(t, reqErr)
		defer resp.Body.Close()

		assert.Equal(t, http.StatusUnauthorized, resp.StatusCode)
	})

	t.Run("rejects invalid GraphQL field against shared schema", func(t *testing.T) {
		body, _ := json.Marshal(map[string]any{
			"query":         `query BadQuery { collection(id: "c1") { nonExistentField } }`,
			"operationName": "BadQuery",
		})
		req, _ := http.NewRequest(http.MethodPost, ts.URL+"/query", bytes.NewReader(body))
		req.Header.Set("Authorization", conformanceBearerToken)

		resp, reqErr := http.DefaultClient.Do(req)
		require.NoError(t, reqErr)
		defer resp.Body.Close()

		assert.Equal(t, http.StatusBadRequest, resp.StatusCode)
	})

	t.Run("serves valid query and presigned byte-range download", func(t *testing.T) {
		body, _ := json.Marshal(map[string]any{
			"query": `query OrganizationByID($organizationId: ID!) {
				organizationById(organizationId: $organizationId) {
					__typename
					... on Organization { id slug }
				}
			}`,
			"operationName": "OrganizationByID",
			"variables":     map[string]any{"organizationId": "org-1"},
		})
		req, _ := http.NewRequest(http.MethodPost, ts.URL+"/query", bytes.NewReader(body))
		req.Header.Set("Authorization", conformanceBearerToken)

		resp, reqErr := http.DefaultClient.Do(req)
		require.NoError(t, reqErr)
		defer resp.Body.Close()

		assert.Equal(t, http.StatusOK, resp.StatusCode)

		rangeReq, _ := http.NewRequest(http.MethodGet, ts.URL+"/download/file-1", nil)
		rangeReq.Header.Set("Range", "bytes=0-4")
		rangeResp, rangeErr := http.DefaultClient.Do(rangeReq)
		require.NoError(t, rangeErr)
		defer rangeResp.Body.Close()

		assert.Equal(t, http.StatusPartialContent, rangeResp.StatusCode)
		raw, _ := io.ReadAll(rangeResp.Body)
		assert.Equal(t, "hello", string(raw))
	})
}
