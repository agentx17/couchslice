/// Why a file was not taken into the library, in words for the user.
class ImportException implements Exception {
  ImportException(this.message);

  final String message;

  @override
  String toString() => message;
}
