import 'package:phoneprint/connect/connection.dart';

const fingerprint =
    '29dbc67c2edf8c4819f8f0efef14948536378a0509d43e129f5e09177ed4c29e';

/// A paired PC at one home address.
Connection testConnection([
  List<String> urls = const ['https://192.168.1.5:8790'],
  String token = 'tok',
]) => Connection.create(urls, fingerprint, token);
