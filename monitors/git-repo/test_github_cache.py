import unittest

from github_cache import build_graphql_query, normalize_repo_node


class TestGitHubCache(unittest.TestCase):
    def test_build_graphql_query_filters_invalid_slugs(self):
        q = build_graphql_query(["hzqtc/genmox", "not a slug", "owner/repo-2"])
        self.assertIn('repository(owner: "hzqtc", name: "genmox")', q)
        self.assertIn('repository(owner: "owner", name: "repo-2")', q)
        self.assertNotIn("not a slug", q)

    def test_normalize_repo_node(self):
        node = {
            "nameWithOwner": "hzqtc/genmox",
            "url": "https://github.com/hzqtc/genmox",
            "stargazerCount": 42,
            "forkCount": 5,
            "latestRelease": {
                "tagName": "v1.4.0",
                "name": "v1.4.0",
                "publishedAt": "2026-11-20T10:00:00Z",
                "url": "https://github.com/hzqtc/genmox/releases/tag/v1.4.0",
            },
            "issues": {
                "totalCount": 2,
                "nodes": [
                    {"number": 12, "title": "Support light mode", "url": "https://github.com/hzqtc/genmox/issues/12"}
                ],
            },
            "pullRequests": {
                "totalCount": 1,
                "nodes": [
                    {"number": 15, "title": "Add sysinfo monitor", "url": "https://github.com/hzqtc/genmox/pull/15", "isDraft": False}
                ],
            },
            "defaultBranchRef": {
                "target": {
                    "statusCheckRollup": {
                        "state": "FAILURE",
                        "contexts": {
                            "nodes": [
                                {"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://example.com/1"},
                                {"name": "tests", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "https://example.com/2"},
                            ]
                        },
                    }
                }
            },
        }
        norm = normalize_repo_node(node)
        self.assertEqual(norm["stars"], 42)
        self.assertEqual(norm["forks"], 5)
        self.assertEqual(norm["release"]["tag"], "v1.4.0")
        self.assertEqual(norm["release"]["date"], "2026-11-20")
        self.assertEqual(norm["issue_count"], 2)
        self.assertEqual(norm["pr_count"], 1)
        self.assertEqual(norm["ci"]["state"], "FAILURE")
        self.assertEqual(norm["ci"]["name"], "tests")
        self.assertEqual(norm["ci"]["url"], "https://example.com/2")


if __name__ == "__main__":
    unittest.main()
