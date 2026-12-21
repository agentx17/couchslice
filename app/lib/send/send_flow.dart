import 'package:flutter/foundation.dart';

import '../api/helper_api.dart';
import '../print/settings_model.dart' show bedTypeKey;
import 'pending_send.dart';

/// The slice being confirmed.
class SendJob {
  const SendJob({
    required this.fileName,
    required this.slice,
    required this.plateType,
  });

  final String fileName;
  final SliceResult slice;

  /// Null when the slice kept the preset's plate type.
  final String? plateType;
}

enum SendStage {
  loading,

  /// The confirmation cannot be shown.
  unavailable,
  confirm,
  sending,

  /// Looking up what the PC knows about an unsure send. Sends nothing.
  checking,

  /// The PC has no record of the request: sending it is a print to confirm.
  neverReceived,

  /// May have printed. Stays until the helper says otherwise, or the user says
  /// they have looked.
  unsure,
  sent,
  notSent,
  alreadySent,

  /// An earlier send of this slice has an unknown outcome.
  mayHavePrinted,

  /// Nothing is waiting and there is nothing more to do here.
  closed,
}

/// Confirming and sending one slice, or (with no [job]) following up a send
/// from earlier.
///
/// One request goes out per tap, never by itself. Every action checks and
/// changes [stage] before it waits for anything, so a second tap does nothing.
class SendFlow extends ChangeNotifier {
  SendFlow({required this.connect, required this.store, this.job});

  /// Null when the phone is not paired.
  final Future<HelperApi?> Function() connect;
  final PendingSendStore store;
  final SendJob? job;

  SendStage stage = SendStage.loading;

  /// The latest send, kept after its outcome to say which file it was; null
  /// before one, or when its record cannot be read.
  PendingSend? pending;
  Health? health;
  String? plateType;

  /// What the helper or the app has to say about this [stage].
  String message = '';
  List<String> warnings = const [];

  /// The slice to be printed, for [SendStage.confirm] and
  /// [SendStage.neverReceived]: its warnings are shown there.
  SliceResult? slice;

  /// Pairing again would help.
  bool unpaired = false;

  bool warningsRead = false;

  /// Whether Print may be tapped.
  bool get ready =>
      bedClear && (slice == null || slice!.notices.isEmpty || warningsRead);

  /// The phone cannot read whether a send is waiting.
  bool storeUnreadable = false;

  bool bedClear = false;
  bool bedLeveling = true, flowCalibration = true, timelapse = false;

  bool _disposed = false;

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  void _changed() {
    if (!_disposed) notifyListeners();
  }

  /// The bed is confirmed afresh for each step.
  void _go(SendStage next, [String text = '']) {
    stage = next;
    message = text;
    bedClear = false;
    warningsRead = false;
    _changed();
  }

  void _failed(HelperException error) =>
      unpaired = error.needsPairing;

  void set({
    bool? bedClear,
    bool? warningsRead,
    bool? bedLeveling,
    bool? flowCalibration,
    bool? timelapse,
  }) {
    this.bedClear = bedClear ?? this.bedClear;
    this.warningsRead = warningsRead ?? this.warningsRead;
    this.bedLeveling = bedLeveling ?? this.bedLeveling;
    this.flowCalibration = flowCalibration ?? this.flowCalibration;
    this.timelapse = timelapse ?? this.timelapse;
    _changed();
  }

  /// An earlier unsure send comes before anything new. [forgotten] is set when
  /// the user has just had the stored one deleted.
  Future<void> start({bool forgotten = false}) async {
    _go(SendStage.loading);
    warnings = const [];
    storeUnreadable = false;
    unpaired = false;
    slice = null;
    try {
      pending = forgotten ? null : await store.load();
    } on FormatException {
      return _go(SendStage.unsure);
    } catch (_) {
      storeUnreadable = true;
      return _go(
        SendStage.unavailable,
        'The phone could not check for an earlier send. Look in Bambu Handy '
        'before printing.',
      );
    }
    if (pending != null) return _go(SendStage.unsure);
    final job = this.job;
    if (job == null) return _go(SendStage.closed);
    try {
      final api = await _api();
      health = await api.health();
      plateType = job.plateType ?? await _slicedPlateType(api, job);
      slice = job.slice;
    } on HelperException catch (error) {
      _failed(error);
      return _go(SendStage.unavailable, error.message);
    }
    _go(SendStage.confirm);
  }

  Future<HelperApi> _api() async =>
      await connect() ??
      (throw HelperException(
        HelperErrorKind.unreachable,
        'This phone is not paired with a PC. Pair it, then try again.',
      ));

  Future<String> _slicedPlateType(HelperApi api, SendJob job) async {
    try {
      final settings = await api.sliceSettings(job.slice.sliceId);
      final type = settings.process[bedTypeKey] ?? settings.machine[bedTypeKey];
      if (type is String && type.isNotEmpty) return type;
    } on HelperException {
      // Said below instead.
    }
    return 'Not known: check which plate Bambu Studio expects';
  }

  /// Sends the confirmed slice.
  Future<void> confirm() async {
    final job = this.job;
    if (stage != SendStage.confirm || !ready || job == null) return;
    final accept = job.slice.notices.isNotEmpty && warningsRead;
    final send = PendingSend(
      requestId: HelperApi.newRequestId(),
      sliceId: job.slice.sliceId,
      fileName: job.fileName,
      printerName: health!.printerName,
      slot: job.slice.slot,
      color: job.slice.color,
      filament: job.slice.filament,
      plateType: plateType!,
      bedLeveling: bedLeveling,
      flowCalibration: flowCalibration,
      timelapse: timelapse,
    );
    _go(SendStage.sending);
    try {
      await store.save(send);
    } catch (_) {
      await _forget();
      return _go(
        SendStage.notSent,
        'The phone could not save the request, so nothing was sent.',
      );
    }
    pending = send;
    await _post(send, repeat: false, acceptWarnings: accept);
  }

  /// Asks the PC what became of the unsure send. Only reads.
  Future<void> checkAgain() async {
    final send = pending;
    if (stage != SendStage.unsure || send == null) return;
    warnings = const [];
    unpaired = false;
    _go(SendStage.checking);
    try {
      final api = await _api();
      final record = await api.sliceInfo(send.sliceId);
      final last = record.send;
      if (last != null && last.requestId == send.requestId) {
        switch (last.status) {
          case SendStatus.sent:
            await _finish(SendStage.sent, '');
          case SendStatus.notSent:
            await _finish(SendStage.notSent, 'The PC did not send it.');
          case SendStatus.unknown:
            _go(
              SendStage.unsure,
              'The PC has this request but does not know whether it printed. '
              'It may still be sending.',
            );
        }
        return;
      }
      if (last?.status == SendStatus.sent) {
        return await _finish(SendStage.alreadySent, 'This slice was already sent.');
      }
      if (last?.status == SendStatus.unknown) {
        return await _finish(
          SendStage.mayHavePrinted,
          'An earlier send of this slice may have printed.',
        );
      }
      health = await api.health();
      slice = record.result;
      _go(SendStage.neverReceived);
    } on HelperException catch (error) {
      _failed(error);
      _go(SendStage.unsure, error.message);
    } catch (_) {
      _go(SendStage.unsure);
    }
  }

  /// Sends a request the PC never got, unchanged, after a new confirmation.
  Future<void> sendAgain() async {
    final send = pending;
    if (stage != SendStage.neverReceived || !ready || send == null) return;
    final accept = (slice?.notices.isNotEmpty ?? false) && warningsRead;
    _go(SendStage.sending);
    await _post(send, repeat: true, acceptWarnings: accept);
  }

  Future<void> _post(
    PendingSend send, {
    required bool repeat,
    required bool acceptWarnings,
  }) async {
    final SendOutcome outcome;
    try {
      final api = await _api();
      outcome = await api.send(
        send.sliceId,
        requestId: send.requestId,
        bedClear: true,
        bedLeveling: send.bedLeveling,
        flowCalibration: send.flowCalibration,
        timelapse: send.timelapse,
        acceptWarnings: acceptWarnings,
      );
    } on HelperException catch (error) {
      _failed(error);
      if (error.sendStatus == 'sent') {
        return _finish(SendStage.alreadySent, error.message);
      }
      if (error.sendStatus == 'unknown') {
        return _finish(SendStage.mayHavePrinted, error.message);
      }
      // A refusal of a repeat says nothing about the first request.
      if (repeat || error.outcomeUnknown) {
        return _go(SendStage.unsure, error.message);
      }
      return _finish(SendStage.notSent, error.message);
    } catch (_) {
      return _go(SendStage.unsure);
    }
    warnings = outcome.warnings;
    switch (outcome.status) {
      case SendStatus.sent:
        await _finish(SendStage.sent, outcome.reason);
      case SendStatus.notSent:
        await _finish(SendStage.notSent, outcome.reason);
      case SendStatus.unknown:
        _go(SendStage.unsure, outcome.reason);
    }
  }

  /// The outcome is known, so the stored request has done its work.
  Future<void> _finish(SendStage next, String text) async {
    await _forget();
    _go(next, text);
  }

  /// False when the stored request is still there.
  Future<bool> _forget() async {
    try {
      await store.clear();
      return true;
    } catch (_) {
      return false;
    }
  }

  /// A new confirmation, after nothing was sent.
  Future<void> tryAgain() async {
    if (stage != SendStage.notSent && stage != SendStage.unavailable) return;
    await start();
  }

  /// Whether [setAside] is offered.
  bool get canSetAside =>
      stage == SendStage.unsure ||
      stage == SendStage.neverReceived ||
      (stage == SendStage.unavailable && storeUnreadable);

  /// The user has looked in Bambu Handy and wants the unsure send set aside.
  Future<void> setAside() async {
    if (!canSetAside) return;
    final from = stage;
    final unreadable = storeUnreadable;
    final other = pending?.sliceId != job?.slice.sliceId;
    _go(SendStage.loading);
    var gone = await _forget();
    if (!gone && unreadable) {
      try {
        await store.wipe();
        gone = true;
      } catch (_) {
        // Said below.
      }
    }
    if (!gone) {
      return _go(
        from,
        'The phone could not forget this send. Close the app and try again.',
      );
    }
    if (job != null && (unreadable || other)) return start(forgotten: true);
    _go(SendStage.closed);
  }
}
