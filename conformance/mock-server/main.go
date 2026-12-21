package main

import (
	"encoding/base64"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/vektah/gqlparser/v2"
	"github.com/vektah/gqlparser/v2/ast"
	"github.com/vektah/gqlparser/v2/parser"
	"github.com/vektah/gqlparser/v2/validator"
)

const (
	conformanceBearerToken = "Bearer conformance-token"
	readHeaderTimeout      = 10 * time.Second
	rangeMatchGroups       = 3
	flakyRetryFailures     = 2
	percentProgressHalf    = 50.0
	percentProgressFull    = 100.0
	exitCodeOK             = 0
	statusOK               = http.StatusOK
	fixtureSecondDocNum    = 2
	fixtureTaskSteps       = 10
	fixtureTaskResult      = 42
)

var (
	rangeHeaderRE  = regexp.MustCompile(`^bytes=(\d+)-(\d*)$`)
	suffixHeaderRE = regexp.MustCompile(`^bytes=-(\d+)$`)
)

type graphqlRequest struct {
	Query         string         `json:"query"`
	OperationName string         `json:"operationName"`
	Variables     map[string]any `json:"variables"`
}

type conformanceServer struct {
	schema        *ast.Schema
	baseURL       string
	mu            sync.Mutex
	files         map[string][]byte
	attemptCounts map[string]int
	pollCounts    map[string]int
	progressLog   []map[string]any
	outputs       map[string]string
	stoppedTasks  []string
}

func newConformanceServer(schema *ast.Schema, baseURL string) *conformanceServer {
	return &conformanceServer{
		schema:  schema,
		baseURL: baseURL,
		files: map[string][]byte{
			"file-1":        []byte("hello conformance 0123456789"),
			"file-flaky-dl": []byte("recovered-download-body"),
		},
		attemptCounts: make(map[string]int),
		pollCounts:    make(map[string]int),
		outputs:       make(map[string]string),
	}
}

func (s *conformanceServer) handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", s.handleHealth)
	mux.HandleFunc("/query", s.handleGraphQL)
	mux.HandleFunc("/upload/", s.handleUpload)
	mux.HandleFunc("/download/", s.handleDownload)

	return mux
}

func (s *conformanceServer) handleHealth(w http.ResponseWriter, _ *http.Request) {
	w.WriteHeader(statusOK)
	_, _ = w.Write([]byte("ok"))
}

func (s *conformanceServer) handleUpload(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPut {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)

		return
	}

	fid := strings.TrimPrefix(r.URL.Path, "/upload/")
	body, err := io.ReadAll(r.Body)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)

		return
	}

	s.mu.Lock()
	key := "put:" + fid
	s.attemptCounts[key]++
	attempt := s.attemptCounts[key]
	s.mu.Unlock()

	switch {
	case fid == "file-flaky-503" && attempt <= flakyRetryFailures:
		http.Error(w, "service unavailable", http.StatusServiceUnavailable)

		return
	case fid == "file-forbidden-403":
		http.Error(w, "forbidden", http.StatusForbidden)

		return
	case fid == "file-always-503":
		http.Error(w, "still unavailable", http.StatusServiceUnavailable)

		return
	}

	s.mu.Lock()
	s.files[fid] = body
	s.mu.Unlock()
	w.WriteHeader(statusOK)
}

func (s *conformanceServer) handleDownload(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)

		return
	}

	fid := strings.TrimPrefix(r.URL.Path, "/download/")
	s.mu.Lock()
	key := "get:" + fid
	s.attemptCounts[key]++
	attempt := s.attemptCounts[key]
	data, ok := s.files[fid]
	s.mu.Unlock()

	if fid == "file-flaky-dl" && attempt == 1 {
		http.Error(w, "rate limited", http.StatusTooManyRequests)

		return
	}

	if !ok {
		http.Error(w, "not found", http.StatusNotFound)

		return
	}

	if rangeHdr := r.Header.Get("Range"); rangeHdr != "" {
		if matches := suffixHeaderRE.FindStringSubmatch(rangeHdr); matches != nil {
			n, _ := strconv.Atoi(matches[1])
			start := max(len(data)-n, 0)

			w.WriteHeader(http.StatusPartialContent)
			_, _ = w.Write(data[start:])

			return
		}

		if matches := rangeHeaderRE.FindStringSubmatch(rangeHdr); len(matches) == rangeMatchGroups {
			start, _ := strconv.Atoi(matches[1])
			end := len(data) - 1
			if matches[2] != "" {
				parsedEnd, _ := strconv.Atoi(matches[2])
				if parsedEnd < end {
					end = parsedEnd
				}
			}

			var slice []byte
			if start >= 0 && start <= end && start < len(data) {
				slice = data[start : end+1]
			}

			w.WriteHeader(http.StatusPartialContent)
			_, _ = w.Write(slice)

			return
		}
	}

	w.WriteHeader(statusOK)
	_, _ = w.Write(data)
}

func (s *conformanceServer) handleGraphQL(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)

		return
	}

	if r.Header.Get("Authorization") != conformanceBearerToken {
		http.Error(w, "unauthorized", http.StatusUnauthorized)

		return
	}

	var req graphqlRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid json", http.StatusBadRequest)

		return
	}

	doc, parseErr := parser.ParseQuery(&ast.Source{Input: req.Query})
	if parseErr != nil {
		writeJSON(w, http.StatusBadRequest, map[string]any{
			"errors": []map[string]any{{"message": parseErr.Error()}},
		})

		return
	}

	opName := req.OperationName
	if opName == "" && len(doc.Operations) > 0 {
		opName = doc.Operations[0].Name
	}

	// Mechanically validate every incoming SDK GraphQL query against shared/schema.gql.
	if errs := validator.Validate(s.schema, doc); len(errs) > 0 {
		errList := make([]map[string]any, 0, len(errs))
		for _, e := range errs {
			errList = append(errList, map[string]any{"message": e.Error()})
		}

		writeJSON(w, http.StatusBadRequest, map[string]any{"errors": errList})

		return
	}

	resp := s.dispatch(opName, req.Variables)
	writeJSON(w, statusOK, resp)
}

func (s *conformanceServer) dispatch(opName string, vars map[string]any) map[string]any {
	switch opName {
	case "CollectionCreate":
		return s.dispatchCollectionCreate(vars)
	case "CollectionTags":
		return s.dispatchCollectionTags(vars)
	case "CollectionTagAdd", "CollectionTagDelete":
		return s.dispatchCollectionTagMutation(opName, vars)
	case "CollectionCollections":
		return s.dispatchCollectionCollections(vars)
	case "CollectionDocuments", "CollectionDocumentsWithData", "CollectionDocumentsWithTags":
		return s.dispatchCollectionDocuments(opName, vars)
	case "CollectionDocumentInCollection":
		return s.dispatchDocumentInCollection(vars)
	case "CollectionDocument":
		return s.dispatchCollectionDocument(vars)
	case "CollectionDocumentSet", "CollectionDocumentDelete",
		"CollectionDocumentTagAdd", "CollectionDocumentTagDelete":
		return s.dispatchDocumentMutation(opName)
	case "CollectionFileCreate":
		return s.dispatchFileCreate(vars)
	case "CollectionFile":
		return s.dispatchFile(vars)
	case "CollectionFiles":
		return s.dispatchFiles(vars)
	case "CollectionFileByKey":
		return s.dispatchFileByKey(vars)
	case "CollectionFilesByKeyPrefix":
		return s.dispatchFilesByKeyPrefix(vars)
	case "CollectionFileDelete", "CollectionFileTagAdd", "CollectionFileTagDelete":
		return s.dispatchFileMutation(opName, vars)
	case "OrganizationByID":
		return s.dispatchOrganization(vars)
	case "DeploymentTasks":
		return map[string]any{
			"data": map[string]any{
				"tasks": []map[string]any{
					{"id": "sim-task", "command": []string{"julia", "simulate.jl"}},
				},
			},
		}
	case "TaskStart":
		taskName := stringVar(vars, "taskName")

		return map[string]any{
			"data": map[string]any{
				"taskStart": map[string]any{"id": "inst-" + taskName},
			},
		}
	case "TaskInstance":
		return s.dispatchTaskInstance(vars)
	case "TaskInstances":
		return s.dispatchTaskInstances(vars)
	case "TaskInstanceUpdateProgress":
		s.mu.Lock()
		s.progressLog = append(s.progressLog, vars)
		s.mu.Unlock()

		return map[string]any{
			"data": map[string]any{
				"taskInstanceUpdateProgress": map[string]any{"id": stringVar(vars, "taskInstanceID")},
			},
		}
	case "TaskInstanceSetOutput":
		s.mu.Lock()
		s.outputs[stringVar(vars, "taskInstanceID")] = stringVar(vars, "value")
		s.mu.Unlock()

		return map[string]any{
			"data": map[string]any{
				"taskInstanceSetOutput": map[string]any{"id": stringVar(vars, "taskInstanceID")},
			},
		}
	case "TaskStop":
		iid := stringVar(vars, "taskInstanceID")
		s.mu.Lock()
		s.stoppedTasks = append(s.stoppedTasks, iid)
		s.mu.Unlock()

		return map[string]any{
			"data": map[string]any{
				"taskStop": map[string]any{"taskInstanceID": iid},
			},
		}
	case "TaskInstanceLogs":
		return map[string]any{
			"data": map[string]any{
				"taskInstance": map[string]any{
					"workload": map[string]any{
						"logs": map[string]any{
							"edges": []map[string]any{
								{"timestamp": "2026-11-30T12:00:01Z", "text": "conformance log 1"},
								{"timestamp": "2026-11-30T12:00:02Z", "text": "conformance log 2"},
							},
							"pageInfo": map[string]any{
								"endCursor":   "2026-11-30T12:00:02Z",
								"hasNextPage": false,
							},
						},
					},
				},
			},
		}
	default:
		return map[string]any{
			"errors": []map[string]any{{"message": "unhandled operation " + opName}},
		}
	}
}

func (s *conformanceServer) dispatchCollectionCreate(vars map[string]any) map[string]any {
	key := stringVar(vars, "key")
	parentID := stringVar(vars, "parentID")

	switch key {
	case "missing-parent":
		return map[string]any{
			"data": map[string]any{
				"collectionCreate": map[string]any{
					"__typename": "CollectionNotFound",
					"id":         parentID,
				},
			},
		}
	case "wrong-org":
		return map[string]any{
			"data": map[string]any{
				"collectionCreate": map[string]any{
					"__typename":              "CollectionOrganizationMismatch",
					"parentID":                parentID,
					"parentOrganizationID":    "other-org",
					"requestedOrganizationID": stringVar(vars, "organizationID"),
				},
			},
		}
	}

	cid := "col-" + key
	if parentID != "" {
		cid = parentID + "/" + key
	}

	return map[string]any{
		"data": map[string]any{
			"collectionCreate": map[string]any{
				"__typename": "Collection",
				"id":         cid,
				"key":        key,
			},
		},
	}
}

func (s *conformanceServer) dispatchCollectionTags(vars map[string]any) map[string]any {
	cid := stringVar(vars, "collectionID")
	if cid == "col-missing" {
		return map[string]any{
			"data": map[string]any{
				"collection": map[string]any{"__typename": "CollectionNotFound", "id": cid},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			"collection": map[string]any{
				"__typename": "Collection",
				"id":         cid,
				"key":        "root",
				"tags":       []map[string]any{{"key": "env", "value": "conformance"}},
			},
		},
	}
}

func (s *conformanceServer) dispatchCollectionTagMutation(opName string, vars map[string]any) map[string]any {
	cid := stringVar(vars, "collectionID")
	field := "collectionTagAdd"
	if opName == "CollectionTagDelete" {
		field = "collectionTagDelete"
	}

	if cid == "col-missing" {
		return map[string]any{
			"data": map[string]any{
				field: map[string]any{"__typename": "CollectionNotFound", "id": cid},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			field: map[string]any{"__typename": "Collection", "id": cid, "key": "root"},
		},
	}
}

func (s *conformanceServer) dispatchCollectionCollections(vars map[string]any) map[string]any {
	after := stringVar(vars, "after")
	if after == "" {
		return map[string]any{
			"data": map[string]any{
				"collection": map[string]any{
					"__typename": "Collection",
					"id":         stringVar(vars, "collectionID"),
					"key":        "root",
					"collections": map[string]any{
						"edges": []map[string]any{
							{"node": map[string]any{"__typename": "Collection", "id": "sub-1", "key": "alpha"}},
						},
						"pageInfo": map[string]any{"hasNextPage": true, "endCursor": "cursor-1"},
					},
				},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			"collection": map[string]any{
				"__typename": "Collection",
				"id":         stringVar(vars, "collectionID"),
				"key":        "root",
				"collections": map[string]any{
					"edges": []map[string]any{
						{"node": map[string]any{"__typename": "Collection", "id": "sub-2", "key": "beta"}},
					},
					"pageInfo": map[string]any{"hasNextPage": false, "endCursor": "cursor-2"},
				},
			},
		},
	}
}

func (s *conformanceServer) dispatchCollectionDocuments(opName string, vars map[string]any) map[string]any {
	after := stringVar(vars, "after")
	includeData := opName == "CollectionDocumentsWithData"
	includeTags := includeData || opName == "CollectionDocumentsWithTags"

	var node map[string]any
	hasNext := false
	cursor := "doc-2"

	if after == "" {
		node = map[string]any{"__typename": "CollectionDocument", "id": "doc-1", "key": "d1"}
		if includeData {
			node["data"] = b64JSON(map[string]any{"n": 1})
		}
		if includeTags {
			node["tags"] = []map[string]any{{"key": "tier", "value": "gold"}}
		}
		hasNext = true
		cursor = "doc-1"
	} else {
		node = map[string]any{"__typename": "CollectionDocument", "id": "doc-2", "key": "d2"}
		if includeData {
			node["data"] = b64JSON(map[string]any{"n": fixtureSecondDocNum})
		}
		if includeTags {
			node["tags"] = []map[string]any{{"key": "tier", "value": "silver"}}
		}
	}

	return map[string]any{
		"data": map[string]any{
			"collection": map[string]any{
				"__typename": "Collection",
				"id":         stringVar(vars, "collectionID"),
				"key":        "root",
				"documents": map[string]any{
					"edges":    []map[string]any{{"node": node}},
					"pageInfo": map[string]any{"hasNextPage": hasNext, "endCursor": cursor},
				},
			},
		},
	}
}

func (s *conformanceServer) dispatchDocumentInCollection(vars map[string]any) map[string]any {
	cid := stringVar(vars, "collectionID")
	key := stringVar(vars, "docKey")

	if cid == "col-missing" {
		return map[string]any{
			"data": map[string]any{
				"collection": map[string]any{"__typename": "CollectionNotFound", "id": cid},
			},
		}
	}

	if key == "missing-doc" {
		return map[string]any{
			"data": map[string]any{
				"collection": map[string]any{"__typename": "Collection", "document": nil},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			"collection": map[string]any{
				"__typename": "Collection",
				"document": map[string]any{
					"__typename": "CollectionDocument",
					"id":         "doc-" + key,
					"key":        key,
				},
			},
		},
	}
}

func (s *conformanceServer) dispatchCollectionDocument(vars map[string]any) map[string]any {
	did := stringVar(vars, "id")
	if did == "doc-notfound" {
		return map[string]any{
			"data": map[string]any{
				"collectionDocument": map[string]any{"__typename": "CollectionDocumentNotFound", "id": did},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			"collectionDocument": map[string]any{
				"__typename": "CollectionDocument",
				"id":         did,
				"key":        "sample",
				"data":       b64JSON(map[string]any{"hello": "conformance"}),
				"tags":       []map[string]any{{"key": "env", "value": "ci"}},
			},
		},
	}
}

func (s *conformanceServer) dispatchDocumentMutation(opName string) map[string]any {
	field := map[string]string{
		"CollectionDocumentSet":       "collectionDocumentSet",
		"CollectionDocumentDelete":    "collectionDocumentDelete",
		"CollectionDocumentTagAdd":    "collectionDocumentTagAdd",
		"CollectionDocumentTagDelete": "collectionDocumentTagDelete",
	}[opName]

	return map[string]any{
		"data": map[string]any{
			field: map[string]any{
				"__typename": "CollectionDocument",
				"id":         "doc-1",
				"key":        "sample",
			},
		},
	}
}

func (s *conformanceServer) dispatchFileCreate(vars map[string]any) map[string]any {
	fkey := stringVar(vars, "key")

	return map[string]any{
		"data": map[string]any{
			"collectionFileCreate": map[string]any{
				"__typename":  "CollectionFile",
				"id":          fkey,
				"key":         fkey,
				"downloadURL": s.baseURL + "/download/" + fkey,
				"uploadURL":   s.baseURL + "/upload/" + fkey,
				"tags":        []map[string]any{},
			},
		},
	}
}

func (s *conformanceServer) dispatchFile(vars map[string]any) map[string]any {
	fid := stringVar(vars, "id")
	if fid == "file-missing" {
		return map[string]any{
			"data": map[string]any{
				"collectionFile": map[string]any{"__typename": "CollectionFileNotFound", "id": fid},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			"collectionFile": map[string]any{
				"__typename":  "CollectionFile",
				"id":          fid,
				"key":         fid,
				"downloadURL": s.baseURL + "/download/" + fid,
				"uploadURL":   s.baseURL + "/upload/" + fid,
				"tags":        []map[string]any{{"key": "fmt", "value": "txt"}},
			},
		},
	}
}

func (s *conformanceServer) dispatchFiles(vars map[string]any) map[string]any {
	return map[string]any{
		"data": map[string]any{
			"collection": map[string]any{
				"__typename": "Collection",
				"id":         stringVar(vars, "collectionID"),
				"key":        "root",
				"files": map[string]any{
					"edges": []map[string]any{
						{
							"node": map[string]any{
								"__typename":  "CollectionFile",
								"id":          "file-1",
								"key":         "file-1",
								"downloadURL": s.baseURL + "/download/file-1",
								"uploadURL":   s.baseURL + "/upload/file-1",
								"tags":        []map[string]any{},
							},
						},
					},
					"pageInfo": map[string]any{"hasNextPage": false, "endCursor": "file-1"},
				},
			},
		},
	}
}

// File IDs equal file keys in this mock, and a key exists once it has content.
func (s *conformanceServer) dispatchFileByKey(vars map[string]any) map[string]any {
	cid := stringVar(vars, "collectionID")
	if cid == "col-missing" {
		return map[string]any{
			"data": map[string]any{
				"collection": map[string]any{"__typename": "CollectionNotFound", "id": cid},
			},
		}
	}

	key := stringVar(vars, "key")
	s.mu.Lock()
	_, ok := s.files[key]
	s.mu.Unlock()

	var file any
	if ok {
		file = map[string]any{
			"id":          key,
			"key":         key,
			"downloadURL": s.baseURL + "/download/" + key,
		}
	}

	return map[string]any{
		"data": map[string]any{
			"collection": map[string]any{"__typename": "Collection", "file": file},
		},
	}
}

func (s *conformanceServer) dispatchFilesByKeyPrefix(vars map[string]any) map[string]any {
	prefix := stringVar(vars, "keyPrefix")

	s.mu.Lock()
	keys := make([]string, 0, len(s.files))
	for key := range s.files {
		if strings.HasPrefix(key, prefix) {
			keys = append(keys, key)
		}
	}
	s.mu.Unlock()
	sort.Strings(keys)

	edges := make([]map[string]any, 0, len(keys))
	for _, key := range keys {
		edges = append(edges, map[string]any{
			"node": map[string]any{
				"__typename":  "CollectionFile",
				"id":          key,
				"key":         key,
				"downloadURL": s.baseURL + "/download/" + key,
			},
		})
	}

	return map[string]any{
		"data": map[string]any{
			"collection": map[string]any{
				"__typename": "Collection",
				"files": map[string]any{
					"edges":    edges,
					"pageInfo": map[string]any{"hasNextPage": false, "endCursor": nil},
				},
			},
		},
	}
}

func (s *conformanceServer) dispatchFileMutation(opName string, vars map[string]any) map[string]any {
	field := map[string]string{
		"CollectionFileDelete":    "collectionFileDelete",
		"CollectionFileTagAdd":    "collectionFileTagAdd",
		"CollectionFileTagDelete": "collectionFileTagDelete",
	}[opName]

	return map[string]any{
		"data": map[string]any{
			field: map[string]any{
				"__typename":  "CollectionFile",
				"id":          stringVar(vars, "id"),
				"key":         "file-1",
				"downloadURL": s.baseURL + "/download/file-1",
				"uploadURL":   s.baseURL + "/upload/file-1",
				"tags":        []map[string]any{},
			},
		},
	}
}

func (s *conformanceServer) dispatchOrganization(vars map[string]any) map[string]any {
	oid := stringVar(vars, "organizationId")
	if oid == "org-missing" {
		return map[string]any{
			"data": map[string]any{
				"organizationById": map[string]any{"__typename": "OrganizationNotFound", "id": oid},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			"organizationById": map[string]any{
				"__typename": "Organization",
				"id":         oid,
				"slug":       "conformance-org",
			},
		},
	}
}

func (s *conformanceServer) dispatchTaskInstance(vars map[string]any) map[string]any {
	iid := stringVar(vars, "taskInstanceID")
	if iid == "inst-missing" {
		return map[string]any{"data": map[string]any{"taskInstance": nil}}
	}

	s.mu.Lock()
	s.pollCounts[iid]++
	pollN := s.pollCounts[iid]
	s.mu.Unlock()

	if iid == "inst-sim-task" && pollN == 1 {
		return map[string]any{
			"data": map[string]any{
				"taskInstance": map[string]any{
					"id":        iid,
					"task":      map[string]any{"id": "sim-task"},
					"createdAt": "2026-11-30T10:00:00Z",
					"input":     b64JSON(map[string]any{"steps": fixtureTaskSteps}),
					"output":    nil,
					"progress":  map[string]any{"value": percentProgressHalf},
					"workload":  map[string]any{"status": "RUNNING", "exitCode": nil, "stoppedReason": nil},
				},
			},
		}
	}

	return map[string]any{
		"data": map[string]any{
			"taskInstance": map[string]any{
				"id":        iid,
				"task":      map[string]any{"id": "sim-task"},
				"createdAt": "2026-11-30T10:00:00Z",
				"input":     b64JSON(map[string]any{"steps": fixtureTaskSteps}),
				"output":    b64JSON(map[string]any{"result": fixtureTaskResult}),
				"progress":  map[string]any{"value": percentProgressFull},
				"workload":  map[string]any{"status": "STOPPED", "exitCode": exitCodeOK, "stoppedReason": nil},
			},
		},
	}
}

func (s *conformanceServer) dispatchTaskInstances(vars map[string]any) map[string]any {
	return map[string]any{
		"data": map[string]any{
			"taskInstances": []map[string]any{
				{
					"id":        "inst-1",
					"task":      map[string]any{"id": stringVar(vars, "taskID")},
					"createdAt": "2026-11-30T10:00:00Z",
					"input":     b64JSON(map[string]any{"steps": fixtureTaskSteps}),
					"output":    b64JSON(map[string]any{"result": fixtureTaskResult}),
					"progress":  map[string]any{"value": percentProgressFull},
					"workload":  map[string]any{"status": "STOPPED", "exitCode": exitCodeOK, "stoppedReason": nil},
				},
			},
		},
	}
}

func stringVar(vars map[string]any, key string) string {
	if vars == nil {
		return ""
	}

	v, ok := vars[key]
	if !ok || v == nil {
		return ""
	}

	if s, ok := v.(string); ok {
		return s
	}

	return fmt.Sprint(v)
}

func b64JSON(v any) string {
	raw, _ := json.Marshal(v)

	return base64.StdEncoding.EncodeToString(raw)
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func loadSchemaFile(path string) (*ast.Schema, error) {
	content, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}

	return gqlparser.LoadSchema(&ast.Source{
		Name:  filepath.Base(path),
		Input: string(content),
	})
}

func main() {
	addr := flag.String("addr", "127.0.0.1:0", "listen address")
	schemaPath := flag.String("schema", "shared/schema.gql", "path to shared/schema.gql")
	flag.Parse()

	schema, err := loadSchemaFile(*schemaPath)
	if err != nil {
		log.Fatalf("failed to load schema %s: %v", *schemaPath, err)
	}

	ln, err := net.Listen("tcp", *addr)
	if err != nil {
		log.Fatalf("failed to listen on %s: %v", *addr, err)
	}

	tcpAddr, ok := ln.Addr().(*net.TCPAddr)
	if !ok || !tcpAddr.IP.IsLoopback() {
		log.Fatalf("conformance mock server must listen on a loopback address, got %s", ln.Addr().String())
	}

	baseURL := fmt.Sprintf("http://127.0.0.1:%d", tcpAddr.Port)
	srv := newConformanceServer(schema, baseURL)
	httpSrv := &http.Server{
		Handler:           srv.handler(),
		ReadHeaderTimeout: readHeaderTimeout,
	}

	fmt.Printf("READY %s\n", baseURL)

	if err := httpSrv.Serve(ln); err != nil {
		log.Fatalf("conformance mock server stopped: %v", err)
	}
}
