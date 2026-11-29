import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api_client.dart';
import '../../core/biometric_sign_in.dart';
import '../../providers/auth_provider.dart';
import '../../ui/ui.dart';

/// "Fingerprint sign-in" switch for the signed-in account (Profile / More).
/// Hidden on phones without a fingerprint set up. [before] rows (e.g. Change
/// password) share the group, under [header].
class FingerprintSection extends ConsumerStatefulWidget {
  final String? header;
  final List<Widget> before;
  const FingerprintSection({super.key, this.header, this.before = const []});

  @override
  ConsumerState<FingerprintSection> createState() => _FingerprintSectionState();
}

class _FingerprintSectionState extends ConsumerState<FingerprintSection> {
  bool _available = false;
  String? _email;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final available = await BiometricSignIn.available();
    final email = available ? await BiometricSignIn.savedEmail() : null;
    if (mounted) {
      setState(() {
        _available = available;
        _email = email;
      });
    }
  }

  /// [accountEmail]: the email, or the mobile number for staff who have no email.
  Future<void> _toggle(bool on, String accountEmail) async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      if (!on) {
        await BiometricSignIn.clear();
        if (mounted) AppToast.info(context, 'Fingerprint sign-in is off');
      } else {
        final password = await _askPassword(accountEmail);
        if (password == null || !mounted) return;
        if (!await BiometricSignIn.confirm('Confirm your fingerprint to turn on fingerprint sign-in')) return;
        final saved = await BiometricSignIn.save(accountEmail, password);
        if (mounted) {
          saved
              ? AppToast.success(context, 'Fingerprint sign-in is on')
              : AppToast.error(context, 'Couldn’t turn on fingerprint sign-in on this phone.');
        }
      }
      await _load();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Asks for the account password and checks it with the server. Null when cancelled.
  Future<String?> _askPassword(String email) async {
    final ctrl = TextEditingController();
    String? error;
    bool checking = false;
    final result = await showAppSheet<String>(
      context,
      builder: (ctx) => StatefulBuilder(builder: (ctx, setSheet) {
        Future<void> check() async {
          if (ctrl.text.isEmpty) return;
          setSheet(() {
            checking = true;
            error = null;
          });
          try {
            await ApiClient().post('/api/auth/login/', data: {'email': email, 'password': ctrl.text, 'remember': false});
            if (ctx.mounted) Navigator.pop(ctx, ctrl.text);
          } on DioException catch (e) {
            final data = e.response?.data;
            final wrong = e.response?.statusCode == 401 &&
                data is Map &&
                '${data['detail'] ?? ''}'.contains('No active account found');
            setSheet(() {
              checking = false;
              // Other refusals (e.g. staff access ended) show the server's own reason
              error = wrong
                  ? 'That password isn’t right.'
                  : e.response == null
                      ? 'Couldn’t check it. Check your connection.'
                      : ApiClient().errorMessage(e);
            });
          } catch (_) {
            setSheet(() {
              checking = false;
              error = 'Couldn’t check it. Try again.';
            });
          }
        }

        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, mainAxisSize: MainAxisSize.min, children: [
          const SheetHeader(
            title: 'Turn on fingerprint sign-in',
            message: 'Enter your password once. It stays encrypted on this phone and is only used after your fingerprint.',
          ),
          TextField(
            controller: ctrl,
            obscureText: true,
            autofocus: true,
            autofillHints: const [AutofillHints.password],
            decoration: InputDecoration(
              labelText: 'Password',
              prefixIcon: const Icon(Icons.lock_outline_rounded),
              errorText: error,
            ),
            onSubmitted: (_) => check(),
          ),
          const SizedBox(height: 16),
          PrimaryButton(label: 'Continue', loading: checking, onPressed: check),
        ]);
      }),
    );
    // After the sheet's closing animation, which still shows the field
    Future.delayed(const Duration(milliseconds: 500), ctrl.dispose);
    return result;
  }

  @override
  Widget build(BuildContext context) {
    // Signing in (where fingerprint may have just been turned on) or out: re-read what's saved
    ref.listen(authProvider.select((s) => s.user?.id), (_, __) => _load());
    final user = ref.watch(authProvider).user;
    if (!_available || user == null) {
      return widget.before.isEmpty
          ? const SizedBox.shrink()
          : GroupedSection(header: widget.header, separatorInset: 58, children: widget.before);
    }
    final on = BiometricSignIn.matches(_email, [user.email, user.phoneNumber]);
    // Staff invited by mobile number may have no email: they sign in with the number.
    final signInId = user.email.trim().isNotEmpty ? user.email : (user.phoneNumber ?? '');
    final canTurnOn = user.hasPassword && signInId.trim().isNotEmpty;
    return GroupedSection(
      header: widget.header,
      separatorInset: 58,
      children: [
        ...widget.before,
        ListRow(
          leading: const RowIcon(Icons.fingerprint_rounded),
          title: 'Fingerprint sign-in',
          subtitle: on
              ? 'Sign in with your fingerprint on this phone'
              : canTurnOn
                  ? 'Skip typing your password next time'
                  : 'Set a password first to use it',
          trailing: Switch(
            value: on,
            onChanged: _busy || (!on && !canTurnOn) ? null : (v) => _toggle(v, signInId),
          ),
          onTap: _busy || (!on && !canTurnOn) ? null : () => _toggle(!on, signInId),
        ),
      ],
    );
  }
}
