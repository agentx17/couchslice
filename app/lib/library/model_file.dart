import 'dart:io';
import 'dart:typed_data';

import 'import_exception.dart';
import 'zip_reader.dart';

enum ModelKind {
  stl('stl'),
  threeMf('3mf');

  const ModelKind(this.extension);

  final String extension;
}

/// What a file turned out to be, judged by its bytes alone.
enum FileContent { stl, threeMf, zip }

/// Throws [ImportException] for anything that is not an STL, 3MF or ZIP.
FileContent sniff(File file) {
  final raf = file.openSync();
  try {
    final length = raf.lengthSync();
    if (length == 0) throw ImportException('The file is empty.');
    final head = raf.readSync(4096);
    if (head.length > 4 &&
        head[0] == 0x50 &&
        head[1] == 0x4b &&
        head[2] == 3 &&
        head[3] == 4) {
      return readZip(raf).any((e) => e.name == '3D/3dmodel.model')
          ? FileContent.threeMf
          : FileContent.zip;
    }
    if (length >= 134) {
      final triangles =
          ByteData.sublistView(head, 80, 84).getUint32(0, Endian.little);
      if (length == 84 + 50 * triangles) return FileContent.stl;
    }
    var text = String.fromCharCodes(head);
    // A UTF-8 byte order mark, read byte by byte.
    if (text.startsWith('\u00ef\u00bb\u00bf')) text = text.substring(3);
    text = text.trimLeft().toLowerCase();
    if (text.startsWith(RegExp('<(!doctype html|html|head|body|script|!--)'))) {
      throw ImportException('This is a web page, not a model. The site may '
          'want you to sign in before downloading.');
    }
    if (text.startsWith('solid') &&
        text.contains('facet') &&
        !head.contains(0)) {
      return FileContent.stl;
    }
    throw ImportException('This is not an STL or 3MF file.');
  } finally {
    raf.closeSync();
  }
}
