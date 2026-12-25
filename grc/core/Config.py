"""Copyright 2024 The GNU Radio Contributors
This file is part of GNU Radio

SPDX-License-Identifier: GPL-2.0-or-later
"""

import os
import re
from os.path import expanduser, normpath, expandvars, exists, join
from collections import OrderedDict

from .. import paths
from . import Constants


_SEMVER_RE = re.compile(r'^v?(\d+)\.(\d+)(?:\.(\d+))?')


def _parse_version_parts(version):
    """Extract numeric (major, minor[, patch]) parts from a version string."""
    if not version:
        return ()
    match = _SEMVER_RE.match(str(version))
    if not match:
        return ()
    return tuple(part for part in match.groups() if part is not None)


class Config(object):
    name = 'GNU Radio Companion (no gui)'
    license = __doc__.strip()
    website = 'https://www.gnuradio.org/'

    def __init__(self, version, install_prefix, version_parts=None, name=None, prefs=None):
        self._gr_prefs = prefs if prefs else DummyPrefs()
        self.version = version
        self.install_prefix = install_prefix
        self.version_parts = tuple(version_parts) if version_parts else _parse_version_parts(version)
        self.enabled_components = self._gr_prefs.get_string(
            'grc', 'enabled_components', '')
        if name:
            self.name = name

    @property
    def cmake_version(self):
        """Return a valid CMake MAJOR.MINOR version string, or '' if unavailable.

        Returns '' for git-hash dev versions, unset values, or placeholder 0.0.
        """
        if len(self.version_parts) < 2:
            return ''
        major, minor = str(self.version_parts[0]), str(self.version_parts[1])
        if not (major.isdigit() and minor.isdigit()):
            return ''
        if int(major) == 0 and int(minor) == 0:
            return ''
        return f'{major}.{minor}'

    @property
    def block_paths(self):
        paths_sources = [
            os.environ.get('GRC_HIER_PATH', ''),
            os.environ.get('GRC_BLOCKS_PATH', ''),
            paths.get_state_directory(),
            self._gr_prefs.get_string('grc', 'local_blocks_path', ''),
            normpath(join(self.install_prefix, os.environ.get('GRC_BLOCKS_DIR', 'share/gnuradio/grc/blocks'))),
            os.environ.get('GRC_HIER_PATH_POST', ''),
            os.environ.get('GRC_BLOCKS_PATH_POST', '')
        ]
        if self.install_prefix == "/usr":
            paths_sources.append(normpath(join("/usr/local", os.environ.get('GRC_BLOCKS_DIR', 'share/gnuradio/grc/blocks'))))

        collected_paths = sum((paths.split(os.pathsep)
                               for paths in paths_sources), [])

        valid_paths = [normpath(expanduser(expandvars(path)))
                       for path in collected_paths if exists(path)]
        # Deduplicate paths to avoid warnings about finding blocks twice, but
        # preserve order of paths
        valid_paths = list(OrderedDict.fromkeys(valid_paths))

        return valid_paths

    @property
    def example_paths(self):
        return [
            self._gr_prefs.get_string('grc', 'examples_path', ''),
            normpath(join(self.install_prefix, os.environ.get('GRC_EXAMPLES_DIR', 'share/gnuradio/examples'))),
        ]

    @property
    def default_flow_graph(self):
        user_default = (
            os.environ.get('GRC_DEFAULT_FLOW_GRAPH') or
            self._gr_prefs.get_string('grc', 'default_flow_graph', '') or
            os.path.join(paths.get_state_directory(), 'default_flow_graph.grc')
        )
        return user_default if exists(user_default) else Constants.DEFAULT_FLOW_GRAPH


class DummyPrefs(object):

    def get_string(self, category, item, default):
        return str(default)

    def set_string(self, category, item, value):
        pass

    def get_long(self, category, item, default):
        return int(default)

    def save(self):
        pass
