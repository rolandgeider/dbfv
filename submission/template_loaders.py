# -*- coding: utf-8 -*-

# This file is part of the DBFV submission site
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with the DBFV site.  If not, see <http://www.gnu.org/licenses/>.

# Standard Library
from pathlib import Path

# Django
from django.conf import settings
from django.template.loaders.filesystem import Loader as FilesystemLoader


DESIGN_CLASSIC = 'classic'
DESIGN_V2 = 'v2'

V2_TEMPLATE_DIR = Path(__file__).resolve().parent / 'templates_v2'


def design_v2_enabled():
    """True if the optional design 2.0 is switched on (DBFV_UI_DESIGN = 'v2')."""
    return getattr(settings, 'DBFV_UI_DESIGN', DESIGN_CLASSIC) == DESIGN_V2


class DesignLoader(FilesystemLoader):
    """
    Serves the templates of design 2.0 from ``submission/templates_v2`` in front
    of the regular templates, but only while ``DBFV_UI_DESIGN = 'v2'``.
    With the default ``'classic'`` it finds nothing and the original templates
    are used unchanged.
    """

    def get_dirs(self):
        return [V2_TEMPLATE_DIR] if design_v2_enabled() else []
