import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:local_auth/local_auth.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'storage.dart';

/// Fingerprint (or face) sign-in on this phone.
///
/// Turning it on keeps the email and password in the phone's encrypted
/// storage (Android Keystore). They are only read after the fingerprint check
/// passes, then used for a normal email sign-in. Saved per server, so the
/// hidden developer server never gets the live account's password.
/// Signing out keeps them (that is what fingerprint sign-in is for);
/// deleting the account, a rejected password or turning it off removes them.
class BiometricSignIn {
  BiometricSignIn._();

  static final _auth = LocalAuthentication();
  static const _store = FlutterSecureStorage();
  static const _kEmail = 'bio_email', _kPassword = 'bio_password', _kServer = 'bio_server';

  /// The phone has a fingerprint (or face) set up that apps can use.
  static Future<bool> available() async {
    if (kIsWeb) return false;
    try {
      if (!await _auth.isDeviceSupported()) return false;
      return (await _auth.getAvailableBiometrics()).isNotEmpty;
    } catch (e) {
      debugPrint('Biometrics check failed: $e');
      return false;
    }
  }

  /// Email that fingerprint sign-in is on for (this server), or null.
  static Future<String?> savedEmail() async {
    try {
      final server = await _store.read(key: _kServer);
      if (server != await AppStorage.getServerUrl()) return null;
      return await _store.read(key: _kEmail);
    } catch (e) {
      debugPrint('Biometric store read failed: $e');
      return null;
    }
  }

  /// Shows the system fingerprint prompt. False when cancelled or failed.
  static Future<bool> confirm(String reason) async {
    try {
      return await _auth.authenticate(localizedReason: reason, biometricOnly: true, persistAcrossBackgrounding: true);
    } on LocalAuthException catch (e) {
      debugPrint('Fingerprint prompt: ${e.code.name}');
      return false;
    } catch (e) {
      debugPrint('Fingerprint prompt failed: $e');
      return false;
    }
  }

  /// Saves the sign-in. False when the phone's encrypted storage failed
  /// (e.g. after a backup restore); sign-in itself carries on regardless.
  static Future<bool> save(String email, String password) async {
    try {
      await _store.write(key: _kEmail, value: email.trim());
      await _store.write(key: _kPassword, value: password);
      await _store.write(key: _kServer, value: await AppStorage.getServerUrl());
      final p = await SharedPreferences.getInstance();
      await p.setStringList(_kDeclined, [...?p.getStringList(_kDeclined)]..remove(_norm(email)));
      return true;
    } catch (e) {
      debugPrint('Biometric store write failed: $e');
      await clear();
      return false;
    }
  }

  /// The saved email and password, only after a passed fingerprint check.
  static Future<({String email, String password})?> unlock() async {
    final email = await savedEmail();
    if (email == null) return null;
    if (!await confirm('Sign in to Eventlaya as $email')) return null;
    try {
      final password = await _store.read(key: _kPassword);
      if (password == null || password.isEmpty) return null;
      return (email: email, password: password);
    } catch (e) {
      debugPrint('Biometric store read failed: $e');
      await clear();
      return null;
    }
  }

  /// Email or mobile number, compared loosely (case, spaces, dashes).
  static String _norm(String s) => s.trim().toLowerCase().replaceAll(RegExp(r'[\s-]'), '');

  /// Whether the saved sign-in is for one of [ids] (the account's email / mobile number).
  static bool matches(String? saved, Iterable<String?> ids) =>
      saved != null && ids.any((id) => id != null && id.trim().isNotEmpty && _norm(id) == _norm(saved));

  /// Keeps fingerprint sign-in working after a password change.
  static Future<void> updatePassword(Iterable<String?> ids, String password) async {
    final saved = await savedEmail();
    if (matches(saved, ids)) await save(saved!, password);
  }

  // "Not now" to the offer after a password sign-in, per account (not secret: plain prefs).
  static const _kDeclined = 'bio_declined';

  /// The user said "not now" for [id] on this phone: don't ask again after sign-in
  /// (they can still turn it on in Profile).
  static Future<bool> declined(String id) async {
    final p = await SharedPreferences.getInstance();
    return (p.getStringList(_kDeclined) ?? const []).contains(_norm(id));
  }

  static Future<void> markDeclined(String id) async {
    final p = await SharedPreferences.getInstance();
    final list = {...?p.getStringList(_kDeclined), _norm(id)}.toList();
    await p.setStringList(_kDeclined, list);
  }

  static Future<void> clear() async {
    try {
      for (final k in [_kEmail, _kPassword, _kServer]) {
        await _store.delete(key: k);
      }
    } catch (e) {
      debugPrint('Biometric store clear failed: $e');
    }
  }
}
