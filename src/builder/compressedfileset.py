# -*- coding: utf-8 -*-
#
# Copyright (c) 2012 Jordi Mas i Hernandez <jmas@softcatala.org>
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 2.1 of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this program; if not, write to the
# Free Software Foundation, Inc., 59 Temple Place - Suite 330,
# Boston, MA 02111-1307, USA.

import gzip
import logging
import os
import shutil
import stat
import tarfile
import tempfile
import zipfile

from .downloadfile import DownloadFile
from .fileset import FileSet


class CompressedFileSet(FileSet):
    def _uncompress(self, filename, report_error):
        CompressedFileSet.uncompress(filename, report_error, self.temp_dir)

    @staticmethod
    def _is_within_directory(real_base_dir, target_path):
        real_target = os.path.realpath(target_path)
        try:
            return os.path.commonpath([real_base_dir, real_target]) == real_base_dir
        except ValueError:
            return False

    @staticmethod
    def _extract_zip(filename, temp_dir):
        real_temp_dir = os.path.realpath(temp_dir)
        real_archive = os.path.realpath(filename)
        os.makedirs(real_temp_dir, exist_ok=True)
        try:
            with zipfile.ZipFile(filename, "r") as zf:
                for info in zf.infolist():
                    member_name = info.filename
                    if stat.S_ISLNK(info.external_attr >> 16):
                        logging.error(
                            "Skipping symlink '{0}' in zip file '{1}'".format(
                                member_name, filename
                            )
                        )
                        continue

                    parts = member_name.replace("\\", "/").split("/")
                    if (
                        "\x00" in member_name
                        or os.path.isabs(member_name)
                        or member_name.startswith(("/", "\\"))
                        or ".." in parts
                    ):
                        logging.error(
                            "Skipping unsafe zip member '{0}' in '{1}'".format(
                                member_name, filename
                            )
                        )
                        continue

                    target_path = os.path.join(real_temp_dir, member_name)
                    if not CompressedFileSet._is_within_directory(
                        real_temp_dir, target_path
                    ):
                        logging.error(
                            "Skipping unsafe zip member '{0}' in '{1}'".format(
                                member_name, filename
                            )
                        )
                        continue

                    real_target = os.path.realpath(target_path)
                    if info.is_dir():
                        os.makedirs(real_target, exist_ok=True)
                        continue

                    if real_target == real_temp_dir or real_target == real_archive:
                        continue

                    os.makedirs(os.path.dirname(real_target), exist_ok=True)
                    with zf.open(info, "r") as src, open(real_target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        except (zipfile.BadZipFile, RuntimeError, OSError) as detail:
            logging.error(
                "Error extracting zip file '{0}': {1}".format(filename, detail)
            )

    @staticmethod
    def _extract_tar(filename, temp_dir, mode):
        real_temp_dir = os.path.realpath(temp_dir)
        real_archive = os.path.realpath(filename)
        os.makedirs(real_temp_dir, exist_ok=True)
        try:
            with tarfile.open(filename, mode) as tf:
                safe_members = []
                for member in tf.getmembers():
                    if member.issym() or member.islnk():
                        logging.error(
                            "Skipping link '{0}' in tar file '{1}'".format(
                                member.name, filename
                            )
                        )
                        continue

                    if os.path.isabs(member.name) or member.name.startswith(
                        ("/", "\\")
                    ):
                        logging.error(
                            "Skipping unsafe tar member '{0}' in '{1}'".format(
                                member.name, filename
                            )
                        )
                        continue

                    try:
                        tarfile.data_filter(member, real_temp_dir)
                    except tarfile.FilterError as detail:
                        logging.error(
                            "Skipping unsafe tar member '{0}' in '{1}': {2}".format(
                                member.name, filename, detail
                            )
                        )
                        continue

                    real_target = os.path.realpath(
                        os.path.join(real_temp_dir, member.name)
                    )
                    if real_target == real_archive:
                        continue

                    safe_members.append(member)

                tf.extractall(path=real_temp_dir, members=safe_members, filter="data")
        except (tarfile.TarError, OSError) as detail:
            logging.error(
                "Error extracting tar file '{0}': {1}".format(filename, detail)
            )

    @staticmethod
    def _extract_gz(filename, temp_dir):
        os.makedirs(temp_dir, exist_ok=True)
        output_path = os.path.join(temp_dir, "ca.po")
        try:
            with gzip.open(filename, "rb") as src, open(output_path, "wb") as dst:
                shutil.copyfileobj(src, dst)
        except (gzip.BadGzipFile, EOFError, OSError) as detail:
            if os.path.exists(output_path):
                os.remove(output_path)
            logging.error(
                "Error extracting gzip file '{0}': {1}".format(filename, detail)
            )

    @staticmethod
    def uncompress(filename, report_error, temp_dir):
        supported = (".zip", "tar.gz", ".gz", "tar.xz")
        if not filename.endswith(supported):
            if report_error:
                msg = "Unsupported file extension for filename: {0}"
                logging.error(msg.format(filename))
            return

        if not os.path.isfile(filename):
            if report_error:
                logging.error("Archive file not found: {0}".format(filename))
            return

        if filename.endswith(".zip"):
            CompressedFileSet._extract_zip(filename, temp_dir)
        elif filename.endswith("tar.gz"):
            CompressedFileSet._extract_tar(filename, temp_dir, "r:gz")
        elif filename.endswith(".gz"):
            # We are assuming that the .gz file will contain a single PO
            CompressedFileSet._extract_gz(filename, temp_dir)
        elif filename.endswith("tar.xz"):
            CompressedFileSet._extract_tar(filename, temp_dir, "r:xz")

    def do(self):
        # Download archive into an isolated directory so concurrent projects
        # sharing the same target filename (e.g. ca.zip) do not collide in CWD.
        basename = os.path.basename(self.filename) if self.filename else ""
        if not basename or basename in (".", ".."):
            logging.error(
                "CompressedFileSet.do: Invalid target filename '{0}'".format(
                    self.filename
                )
            )
            return

        with tempfile.TemporaryDirectory() as download_dir:
            archive_path = os.path.join(download_dir, basename)
            download = DownloadFile()
            download.get_file(self.url, archive_path)
            if os.path.isfile(archive_path):
                self._uncompress(archive_path, True)

        self.build()
