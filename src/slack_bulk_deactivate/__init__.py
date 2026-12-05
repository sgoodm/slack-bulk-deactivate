"""Bulk-deactivate Slack members from a CSV by driving the admin page in a browser."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("slack-bulk-deactivate")
except PackageNotFoundError:  # running from a source tree that isn't installed
    __version__ = "0+unknown"
