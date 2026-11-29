import 'package:flutter/material.dart';
import '../data/favourites.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:package_info_plus/package_info_plus.dart';
import '../../core/legal.dart';
import '../../core/storage.dart';
import '../../payments/my_payments_screen.dart';
import '../../providers/auth_provider.dart';
import '../../screens/common/fingerprint_section.dart';
import '../../screens/common/session.dart';
import '../../screens/login_screen.dart';
import '../../models/app_user.dart';
import '../../screens/staff/staff_shell.dart' show UserAvatar;
import '../../ui/ui.dart';
import '../attendee_shell.dart';
import '../providers/pass_providers.dart';
import '../../providers/modules_provider.dart';
import '../../reviews/review_lists.dart';
import '../widgets/attendee_widgets.dart';
import '../widgets/verify_banner.dart';
import 'account_screens.dart';
import 'create_account_screen.dart';
import 'verify_email_screen.dart';

/// Opens the sign-in screen on top of the attendee app. Resolves to true
/// when an attendee signed in (organizers / staff continue to their app).
Future<bool> openSignIn(BuildContext context) async {
  final ok = await Navigator.of(context, rootNavigator: true).push<bool>(
    MaterialPageRoute(fullscreenDialog: true, builder: (_) => const LoginScreen()),
  );
  return ok == true;
}

Future<T?> _push<T>(BuildContext context, Widget page) =>
    Navigator.of(context).push<T>(MaterialPageRoute(builder: (_) => page));

/// Attendee sign-up (then sign in + email verification).
Future<void> openCreateAccount(BuildContext context) async {
  final ok = await Navigator.of(context, rootNavigator: true).push<bool>(
    MaterialPageRoute(fullscreenDialog: true, builder: (_) => const CreateAccountScreen()),
  );
  if (ok == true && context.mounted) AppToast.success(context, 'Welcome to Eventlaya');
}

Future<void> openEditProfile(BuildContext context) => _push(context, const EditProfileScreen());
Future<void> openChangePassword(BuildContext context) => _push(context, const ChangePasswordScreen());
Future<void> openMyReviews(BuildContext context) => _push(context, const MyReviewsScreen());
Future<void> openMyInquiries(BuildContext context) => _push(context, const MyInquiriesScreen());
Future<void> openVerifyEmail(BuildContext context) => _push(context, const VerifyEmailScreen());

/// Profile: sign in / account, view switching, app info.
class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});

  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen> {
  String _version = '';
  String? _server;

  @override
  void initState() {
    super.initState();
    PackageInfo.fromPlatform().then((i) {
      if (mounted) setState(() => _version = i.version);
    }).catchError((_) {});
    AppStorage.getServerUrl().then((v) {
      if (mounted) setState(() => _server = v);
    });
  }

  @override
  Widget build(BuildContext context) {
    final user = ref.watch(authProvider).user;
    final passes = ref.watch(passesProvider).valueOrNull ?? const [];
    final operator = user != null && (user.isAdmin || user.isStaff || user.isVendor);
    final reviews = ref.watch(moduleEnabledProvider(AppModule.reviews));
    final marketplace = ref.watch(moduleEnabledProvider(AppModule.marketplace));
    final payments = ref.watch(moduleEnabledProvider(AppModule.payments));
    final favourites = ref.watch(moduleEnabledProvider(AppModule.favourites));
    final customServer = _server != null && _server != AppStorage.defaultServerUrl;

    return AppScaffold(
      title: 'Profile',
      compact: true,
      slivers: [
        SliverToBoxAdapter(child: user == null ? const _SignInCard() : _ProfileHeader(user: user)),
        if (user != null) ...[
          const SliverToBoxAdapter(
            child: VerifyEmailBanner(message: 'Verify your email to keep your tickets on every device.'),
          ),
          if (operator)
            SliverToBoxAdapter(
              child: GroupedSection(
                separatorInset: 58,
                children: [
                  ListRow(
                    leading: RowIcon(user.isStaff
                        ? Icons.qr_code_scanner_rounded
                        : user.isVendor
                            ? Icons.storefront_rounded
                            : Icons.dashboard_rounded),
                    title: user.isStaff
                        ? 'Back to gate staff view'
                        : user.isVendor
                            ? 'Back to business view'
                            : 'Back to organizer view',
                    chevron: true,
                    onTap: () => switchToRoleView(context, ref),
                  ),
                ],
              ),
            ),
        ],
        SliverToBoxAdapter(
          child: GroupedSection(
            header: 'My activity',
            separatorInset: 58,
            children: [
              ListRow(
                leading: const RowIcon(Icons.confirmation_number_rounded),
                title: 'My tickets',
                value: passes.isEmpty ? null : '${passes.length}',
                chevron: true,
                onTap: () => AttendeeShell.openTickets(context),
              ),
              if (user != null && favourites)
                ListRow(
                  leading: const RowIcon(Icons.favorite_rounded, background: AppColors.brand),
                  title: 'Favourites',
                  chevron: true,
                  onTap: () => _push(context, const SavedEventsScreen()),
                ),
              if (user != null && reviews)
                ListRow(
                  leading: const RowIcon(Icons.star_rounded, background: AppColors.marigold),
                  title: 'My reviews',
                  chevron: true,
                  onTap: () => openMyReviews(context),
                ),
              if (user != null && marketplace)
                ListRow(
                  leading: const RowIcon(Icons.forum_rounded, background: AppColors.success),
                  title: 'My inquiries',
                  chevron: true,
                  onTap: () => openMyInquiries(context),
                ),
              if (payments)
                ListRow(
                  leading: const RowIcon(Icons.receipt_long_rounded, background: AppColors.ink600),
                  title: 'My payments',
                  chevron: true,
                  onTap: () => _push(context, const MyPaymentsScreen()),
                ),
            ],
          ),
        ),
        if (user != null)
          SliverToBoxAdapter(
            child: FingerprintSection(
              header: 'Sign-in & security',
              before: [
                ListRow(
                  leading: const RowIcon(Icons.lock_rounded, background: AppColors.ink600),
                  title: user.hasPassword ? 'Change password' : 'Set a password',
                  subtitle: user.socialProviders.isEmpty
                      ? null
                      : 'Signed in with ${user.socialProviders.map((p) => p[0].toUpperCase() + p.substring(1)).join(' & ')}',
                  chevron: true,
                  onTap: () => openChangePassword(context),
                ),
              ],
            ),
          ),
        // Always visible, signed in or not (Play Store: privacy policy reachable in the app).
        // Signed in, "Delete account" below replaces the deletion info page.
        SliverToBoxAdapter(child: LegalSection(deleteInfo: user == null)),
        if (user != null)
          SliverToBoxAdapter(
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              PrimaryButton(
                label: 'Sign out',
                icon: Icons.logout_rounded,
                tone: ButtonTone.danger,
                tonal: true,
                onPressed: () => confirmSignOut(context, ref),
              ),
              if (!user.isSuperAdmin)
                TextButton(
                  onPressed: () => deleteAccountFlow(context, ref),
                  child: Text('Delete account', style: AppType.body(14, weight: FontWeight.w600, color: AppColors.ink500)),
                ),
            ]),
          ),
        // One quiet line for support ("which version are you on?"); the dev server shows only when changed.
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.only(top: 12, bottom: 8),
            child: Text(
              [
                if (_version.isNotEmpty) 'Eventlaya $_version',
                if (customServer) _server!.replaceFirst(RegExp(r'^https?://'), ''),
              ].join(' · '),
              textAlign: TextAlign.center,
              style: AppType.body(12, color: AppColors.ink400),
            ),
          ),
        ),
      ],
    );
  }
}

/// Signed-in header: photo, name, email (or mobile), role for organizers /
/// staff / businesses, and Edit profile.
class _ProfileHeader extends StatelessWidget {
  final AppUser user;
  const _ProfileHeader({required this.user});

  @override
  Widget build(BuildContext context) {
    final role = switch (user.role) {
      UserRole.superadmin => 'Superadmin',
      UserRole.organizer => 'Organizer',
      UserRole.staff => 'Gate staff',
      UserRole.vendor => 'Business',
      _ => null,
    };
    final contact = user.email.trim().isNotEmpty ? user.email : (user.phoneNumber ?? '');
    final org = (user.organizationName ?? '').trim();
    final faded = Colors.white.withValues(alpha: 0.82);
    return Container(
      margin: const EdgeInsets.only(bottom: 20),
      decoration: BoxDecoration(gradient: brandGradient, borderRadius: BorderRadius.circular(AppRadius.xl + 4)),
      padding: const EdgeInsets.fromLTRB(18, 18, 18, 16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          Container(
            padding: const EdgeInsets.all(3),
            decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.35), shape: BoxShape.circle),
            child: UserAvatar(user: user, size: 64),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(user.fullName,
                  maxLines: 2, overflow: TextOverflow.ellipsis, style: AppType.heading(21, color: Colors.white)),
              if (contact.isNotEmpty) ...[
                const SizedBox(height: 2),
                Text(contact, maxLines: 1, overflow: TextOverflow.ellipsis, style: AppType.body(14, color: faded)),
              ],
              if (org.isNotEmpty)
                Text(org, maxLines: 1, overflow: TextOverflow.ellipsis, style: AppType.body(13, color: faded)),
              if (role != null) ...[
                const SizedBox(height: 8),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.18),
                    borderRadius: BorderRadius.circular(99),
                  ),
                  child: Text(role, style: AppType.body(12, weight: FontWeight.w700, color: Colors.white)),
                ),
              ],
            ]),
          ),
        ]),
        const SizedBox(height: 16),
        PrimaryButton(
          label: 'Edit profile',
          icon: Icons.edit_rounded,
          tone: ButtonTone.onDark,
          tonal: true,
          onPressed: () => openEditProfile(context),
        ),
      ]),
    );
  }
}

/// Signed-out hero: why sign in, Sign in / Create account.
class _SignInCard extends StatelessWidget {
  const _SignInCard();

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(bottom: 24),
      decoration: BoxDecoration(gradient: brandGradient, borderRadius: BorderRadius.circular(AppRadius.xl + 4)),
      padding: const EdgeInsets.fromLTRB(20, 22, 20, 20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            width: 52,
            height: 52,
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.18),
              shape: BoxShape.circle,
              border: Border.all(color: Colors.white.withValues(alpha: 0.35)),
            ),
            child: const Icon(Icons.person_rounded, color: Colors.white, size: 28),
          ),
          const SizedBox(height: 14),
          Text("You're browsing as a guest", style: AppType.heading(22, color: Colors.white)),
          const SizedBox(height: 4),
          Text(
            'Sign in to keep your passes on every device, vote with your ticket and review events. Organizers and gate staff sign in here too.',
            style: AppType.body(14, color: Colors.white.withValues(alpha: 0.82)),
          ),
          const SizedBox(height: 18),
          PrimaryButton(
            label: 'Sign in',
            tone: ButtonTone.onDark,
            icon: Icons.login_rounded,
            onPressed: () => openSignIn(context),
          ),
          const SizedBox(height: 8),
          PrimaryButton(
            label: 'Create account',
            tone: ButtonTone.onDark,
            tonal: true,
            onPressed: () => openCreateAccount(context),
          ),
        ],
      ),
    );
  }
}
