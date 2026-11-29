import 'dart:io';
import 'dart:typed_data';

import 'package:file_saver/file_saver.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import '../models/models.dart';

/// Hands a local PDF file to the OS share sheet. A fake replaces it in tests (no plugin needed).
abstract interface class Sharer {
  Future<void> sharePdf(String filePath, {String? subject});
}

/// Writes the downloaded PDF to a temporary file and returns its path.
typedef PdfStager = Future<String> Function(ReportPdf pdf);

/// Real [Sharer] over share_plus.
class SharePlusSharer implements Sharer {
  const SharePlusSharer();

  @override
  Future<void> sharePdf(String filePath, {String? subject}) async {
    await SharePlus.instance.share(
      ShareParams(
        files: [XFile(filePath, mimeType: 'application/pdf')],
        subject: subject,
      ),
    );
  }
}

/// Removes every staged report PDF (they contain the plate).
typedef PdfCleaner = Future<void> Function();

/// Dedicated subfolder of the temp dir that only ever holds the PDF being shared.
const shareFolderName = 'report_share';

Directory _shareDir(Directory base) =>
    Directory('${base.path}${Platform.pathSeparator}$shareFolderName');

/// Deletes the share folder (best effort: a failure must never block the flow).
///
/// Not called right after `sharePdf` returns: on Android the receiving app may still be reading the
/// file once the share sheet is gone. So the folder is cleared on the NEXT share and on "Nueva inspección".
Future<void> clearStagedPdfsIn(Directory base) async {
  try {
    final dir = _shareDir(base);
    if (await dir.exists()) await dir.delete(recursive: true);
  } on FileSystemException {
    // Best effort; the OS also purges the temp directory.
  }
}

/// Writes [pdf] into the share folder under [base], after clearing older staged files.
/// The file name is already sanitised by the API layer.
Future<String> stagePdfIn(Directory base, ReportPdf pdf) async {
  await clearStagedPdfsIn(base);
  final dir = await _shareDir(base).create(recursive: true);
  final file = File('${dir.path}${Platform.pathSeparator}${pdf.filename}');
  await file.writeAsBytes(pdf.bytes, flush: true);
  return file.path;
}

/// Default [PdfStager]: app temp directory.
Future<String> stagePdfInTemp(ReportPdf pdf) async =>
    stagePdfIn(await getTemporaryDirectory(), pdf);

/// Default [PdfCleaner]: app temp directory.
Future<void> clearStagedPdfs() async =>
    clearStagedPdfsIn(await getTemporaryDirectory());

/// Saves a PDF where the user chooses ("Guardar como" on Windows, the system file picker on Android).
/// A fake replaces it in tests.
abstract interface class PdfSaver {
  /// True when saved, false when the user cancelled the dialog.
  Future<bool> savePdf(ReportPdf pdf);
}

/// Real [PdfSaver] over file_saver.
class FileSaverPdfSaver implements PdfSaver {
  const FileSaverPdfSaver();

  @override
  Future<bool> savePdf(ReportPdf pdf) async {
    final name = pdf.filename.toLowerCase().endsWith('.pdf')
        ? pdf.filename.substring(0, pdf.filename.length - 4)
        : pdf.filename;
    final path = await FileSaver.instance.saveAs(
      name: name,
      bytes: Uint8List.fromList(pdf.bytes),
      fileExtension: 'pdf',
      mimeType: MimeType.pdf,
    );
    return path != null && path.isNotEmpty;
  }
}
