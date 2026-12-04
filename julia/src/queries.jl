"""
Canonical GraphQL operation documents matching `python/queries.gql` and PR #87 extensions.
"""

const GQL_COLLECTION_CREATE = """
mutation CollectionCreate(\$organizationID: ID!, \$key: ID!, \$parentID: ID) {
  collectionCreate(
    organizationID: \$organizationID
    key: \$key
    parentID: \$parentID
  ) {
    __typename
    ... on Collection {
      id
      key
    }
    ... on CollectionNotFound {
      id
    }
    ... on CollectionOrganizationMismatch {
      parentID
      parentOrganizationID
      requestedOrganizationID
    }
  }
}
"""

const GQL_COLLECTION_DELETE = """
mutation CollectionDelete(\$id: ID!) {
  collectionDelete(id: \$id) {
    __typename
    ... on Collection {
      id
      key
    }
    ... on CollectionNotFound {
      id
    }
    ... on CollectionNotEmpty {
      id
    }
  }
}
"""

const GQL_COLLECTION_TAGS = """
query CollectionTags(\$collectionID: ID!) {
  collection(id: \$collectionID) {
    __typename
    ... on Collection {
      id
      key
      tags {
        key
        value
      }
    }
    ... on CollectionNotFound {
      id
    }
  }
}
"""

const GQL_COLLECTION_COLLECTIONS = """
query CollectionCollections(
  \$collectionID: ID!
  \$tag: TagInput
  \$after: ID
  \$first: Int
) {
  collection(id: \$collectionID) {
    __typename
    ... on Collection {
      id
      key
      collections(after: \$after, first: \$first, tag: \$tag) {
        edges {
          node {
            ... on Collection {
              id
              key
            }
          }
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
  }
}
"""

const GQL_COLLECTION_TAG_ADD = """
mutation CollectionTagAdd(\$collectionID: ID!, \$tag: TagInput!) {
  collectionTagAdd(collectionID: \$collectionID, tag: \$tag) {
    __typename
    ... on Collection {
      id
      key
    }
    ... on CollectionNotFound {
      id
    }
  }
}
"""

const GQL_COLLECTION_TAG_DELETE = """
mutation CollectionTagDelete(\$collectionID: ID!, \$key: String!) {
  collectionTagDelete(collectionID: \$collectionID, key: \$key) {
    __typename
    ... on Collection {
      id
      key
    }
    ... on CollectionNotFound {
      id
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENT = """
query CollectionDocument(\$id: ID!) {
  collectionDocument(id: \$id) {
    __typename
    ... on CollectionDocument {
      id
      key
      data
      tags {
        key
        value
      }
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENT_IN_COLLECTION = """
query CollectionDocumentInCollection(\$collectionID: ID!, \$docKey: ID!) {
  collection(id: \$collectionID) {
    __typename
    ... on Collection {
      document(key: \$docKey) {
        __typename
        ... on CollectionDocument {
          id
          key
        }
      }
    }
    ... on CollectionNotFound {
      id
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENT_SET = """
mutation CollectionDocumentSet(
  \$collectionID: ID!
  \$key: ID!
  \$data: Base64JSON!
) {
  collectionDocumentSet(collectionID: \$collectionID, key: \$key, data: \$data) {
    __typename
    ... on CollectionDocument {
      id
      key
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENT_DELETE = """
mutation CollectionDocumentDelete(\$id: ID!) {
  collectionDocumentDelete(id: \$id) {
    __typename
    ... on CollectionDocument {
      id
      key
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENT_TAG_ADD = """
mutation CollectionDocumentTagAdd(\$id: ID!, \$tag: TagInput!) {
  collectionDocumentTagAdd(id: \$id, tag: \$tag) {
    __typename
    ... on CollectionDocument {
      id
      key
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENT_TAG_DELETE = """
mutation CollectionDocumentTagDelete(\$id: ID!, \$tag_key: String!) {
  collectionDocumentTagDelete(id: \$id, key: \$tag_key) {
    __typename
    ... on CollectionDocument {
      id
      key
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENTS = """
query CollectionDocuments(
  \$collectionID: ID!
  \$tag: TagInput
  \$after: ID
  \$first: Int
) {
  collection(id: \$collectionID) {
    __typename
    ... on Collection {
      id
      key
      documents(after: \$after, first: \$first, tag: \$tag) {
        edges {
          node {
            __typename
            ... on CollectionDocument {
              id
              key
            }
          }
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENTS_WITH_TAGS = """
query CollectionDocumentsWithTags(
  \$collectionID: ID!
  \$tag: TagInput
  \$after: ID
  \$first: Int
) {
  collection(id: \$collectionID) {
    __typename
    ... on Collection {
      id
      key
      documents(after: \$after, first: \$first, tag: \$tag) {
        edges {
          node {
            __typename
            ... on CollectionDocument {
              id
              key
              tags {
                key
                value
              }
            }
          }
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
  }
}
"""

const GQL_COLLECTION_DOCUMENTS_WITH_DATA = """
query CollectionDocumentsWithData(
  \$collectionID: ID!
  \$tag: TagInput
  \$after: ID
  \$first: Int
) {
  collection(id: \$collectionID) {
    __typename
    ... on Collection {
      id
      key
      documents(after: \$after, first: \$first, tag: \$tag) {
        edges {
          node {
            __typename
            ... on CollectionDocument {
              id
              key
              data
              tags {
                key
                value
              }
            }
          }
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
  }
}
"""

const GQL_COLLECTION_FILE_CREATE = """
mutation CollectionFileCreate(\$collectionID: ID!, \$key: ID!) {
  collectionFileCreate(collectionID: \$collectionID, key: \$key) {
    __typename
    ... on CollectionFile {
      id
      key
      downloadURL
      uploadURL
      tags {
        key
        value
      }
    }
  }
}
"""

const GQL_COLLECTION_FILE_DELETE = """
mutation CollectionFileDelete(\$id: ID!) {
  collectionFileDelete(id: \$id) {
    __typename
    ... on CollectionFile {
      id
      key
    }
    ... on CollectionFileNotFound {
      id
    }
  }
}
"""

const GQL_COLLECTION_FILES = """
query CollectionFiles(
  \$collectionID: ID!
  \$tag: TagInput
  \$after: ID
  \$first: Int
) {
  collection(id: \$collectionID) {
    __typename
    ... on Collection {
      id
      key
      files(after: \$after, first: \$first, tag: \$tag) {
        edges {
          node {
            __typename
            ... on CollectionFile {
              id
              key
              downloadURL
              uploadURL
              tags {
                key
                value
              }
            }
          }
        }
        pageInfo {
          hasNextPage
          endCursor
        }
      }
    }
  }
}
"""

const GQL_COLLECTION_FILE_TAG_ADD = """
mutation CollectionFileTagAdd(\$id: ID!, \$tag: TagInput!) {
  collectionFileTagAdd(id: \$id, tag: \$tag) {
    __typename
    ... on CollectionFile {
      id
      key
    }
  }
}
"""

const GQL_COLLECTION_FILE_TAG_DELETE = """
mutation CollectionFileTagDelete(\$id: ID!, \$tag_key: String!) {
  collectionFileTagDelete(id: \$id, key: \$tag_key) {
    __typename
    ... on CollectionFile {
      id
      key
    }
  }
}
"""

const GQL_COLLECTION_FILE = """
query CollectionFile(\$id: ID!) {
  collectionFile(id: \$id) {
    __typename
    ... on CollectionFile {
      id
      key
      downloadURL
      uploadURL
      tags {
        key
        value
      }
    }
    ... on CollectionFileNotFound {
      id
    }
  }
}
"""

const GQL_DEPLOYMENT_TASKS = """
query DeploymentTasks(\$organizationSlug: String!, \$deployID: ID!) {
  tasks(organizationSlug: \$organizationSlug, deployID: \$deployID) {
    id
    command
  }
}
"""

const GQL_TASK_INSTANCE = """
query TaskInstance(\$taskInstanceID: ID!) {
  taskInstance(taskInstanceID: \$taskInstanceID) {
    id
    task {
      id
    }
    createdAt
    input
    output
    progress {
      value
    }
    workload {
      status
      exitCode
    }
  }
}
"""

const GQL_TASK_INSTANCES = """
query TaskInstances(\$organizationSlug: String!, \$deployID: ID!, \$taskID: ID!) {
  taskInstances(
    organizationSlug: \$organizationSlug
    deployID: \$deployID
    taskID: \$taskID
  ) {
    id
    task {
      id
    }
    createdAt
    input
    output
    progress {
      value
    }
    workload {
      status
      exitCode
    }
  }
}
"""

const GQL_TASK_START = """
mutation TaskStart(
  \$organizationSlug: String!
  \$deployID: ID!
  \$taskName: String!
  \$input: String
) {
  taskStart(
    input: {
      organizationSlug: \$organizationSlug
      deployID: \$deployID
      taskName: \$taskName
      input: \$input
    }
  ) {
    id
  }
}
"""

const GQL_TASK_INSTANCE_UPDATE_PROGRESS = """
mutation TaskInstanceUpdateProgress(
  \$taskInstanceID: ID!
  \$value: Float
  \$message: String
) {
  taskInstanceUpdateProgress(
    taskInstanceID: \$taskInstanceID
    value: \$value
    message: \$message
  ) {
    id
  }
}
"""

const GQL_TASK_INSTANCE_SET_OUTPUT = """
mutation TaskInstanceSetOutput(\$taskInstanceID: ID!, \$value: String!) {
  taskInstanceSetOutput(taskInstanceID: \$taskInstanceID, value: \$value) {
    id
  }
}
"""

const GQL_TASK_STOP = """
mutation TaskStop(\$taskInstanceID: ID!) {
  taskStop(taskInstanceID: \$taskInstanceID) {
    taskInstanceID
  }
}
"""

const GQL_TASK_INSTANCE_LOGS_WITH_AFTER = """
query TaskInstanceLogs(\$taskInstanceID: ID!, \$last: Int, \$after: Time) {
  taskInstance(taskInstanceID: \$taskInstanceID) {
    workload {
      logs(last: \$last, after: \$after) {
        edges {
          timestamp
          text
        }
        pageInfo {
          endCursor
          hasNextPage
        }
      }
    }
  }
}
"""

const GQL_TASK_INSTANCE_LOGS = """
query TaskInstanceLogs(\$taskInstanceID: ID!, \$last: Int) {
  taskInstance(taskInstanceID: \$taskInstanceID) {
    workload {
      logs(last: \$last) {
        edges {
          timestamp
          text
        }
        pageInfo {
          endCursor
          hasNextPage
        }
      }
    }
  }
}
"""

const GQL_ORGANIZATION_BY_ID = """
query OrganizationByID(\$organizationId: ID!) {
  organizationById(organizationId: \$organizationId) {
    __typename
    ... on Organization {
      id
      slug
    }
    ... on OrganizationNotFound {
      id
    }
  }
}
"""
