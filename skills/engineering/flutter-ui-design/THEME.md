# THEME — tokens into ThemeData, and the Material 3 anti-defaults

Goal: one token file drives both themes; the stock-M3 tells are all corrected. Read this when setting up or fixing theming.

The values are the **MS Engineering Labs** look. A repo that carries its own token file (`design/tokens.json`) or brand puts those values in the same classes and keeps everything else here.

## 1. Tokens in plain Dart

Keep tokens as `const`, importing only `package:flutter/material.dart` (for `Color`, `Curves`). They are data, not widgets.

```dart
/// Spacing — 8-dp rhythm, 4 for tight pairs. The only gaps allowed in the app.
abstract final class Space {
  static const xs = 4.0, sm = 8.0, md = 12.0, lg = 16.0;
  static const xl = 24.0, xxl = 32.0, xxxl = 48.0, huge = 64.0;
}

/// Radius — chosen by component role. Panels, charts and swatches are square.
abstract final class Radii {
  static const sm = 2.0;     // buttons, inputs, menus, tags
  static const md = 6.0;     // cards, dialogs
  static const full = 999.0; // status dots, avatars
}

/// Motion — durations + the one easing curve. Refactoring UI: motion earns its place.
abstract final class Motion {
  static const fast = Duration(milliseconds: 100);   // state layers
  static const base = Duration(milliseconds: 200);   // most transitions
  static const slow = Duration(milliseconds: 300);   // page / shared-axis
  static const curve = Curves.easeOutCubic;          // M3 "emphasized" feel
}
```

## 2. Colour — every value written, none derived

The brand is neutral, so the only hues on a screen are the ones that mean something. `ColorScheme.fromSeed` works against that: it tints every surface towards the seed and invents a `secondary` and a `tertiary` nobody chose. Write the palette, in both brightnesses.

```dart
class Palette {
  const Palette._({
    required this.ground, required this.surface1, required this.surface2,
    required this.line, required this.ink, required this.inkMuted,
    required this.danger, required this.onDanger,
    required this.gain, required this.signal,
  });

  factory Palette.of(Brightness b) => b == Brightness.dark ? _dark : _light;

  static const _light = Palette._(
    ground: Color(0xFFF6F7F8), surface1: Color(0xFFFFFFFF),
    surface2: Color(0xFFECEEF0), line: Color(0xFFD6DADE),
    ink: Color(0xFF0F1113), inkMuted: Color(0xFF58616B),
    danger: Color(0xFFB3261E), onDanger: Color(0xFFFFFFFF),
    gain: Color(0xFF167346), signal: Color(0xFFA07F00),
  );
  static const _dark = Palette._(
    ground: Color(0xFF0F1113), surface1: Color(0xFF16191C),
    surface2: Color(0xFF22262A), line: Color(0xFF2C3136),
    ink: Color(0xFFF6F7F8), inkMuted: Color(0xFF9AA3AD),
    danger: Color(0xFFFF8A80), onDanger: Color(0xFF0F1113),
    gain: Color(0xFF6FD3A0), signal: Color(0xFFFFCC00),
  );

  final Color ground;   // the page
  final Color surface1; // cards, dialogs, menus
  final Color surface2; // inputs, the chosen one of a set
  final Color line;     // hairlines; decorative, never a control's only edge
  final Color ink;      // text, focus, the one filled button
  final Color inkMuted; // secondary text
  final Color danger;   // errors and destructive actions only
  final Color onDanger;
  final Color gain;     // a good figure, always with a sign or an arrow
  final Color signal;   // a mark that needs attention; not for text
}
```

Widgets read the `ColorScheme`; only `gain` and `signal`, which have no Material role, are read from `Palette.of(Theme.of(context).brightness)`. Colours that carry the app's own meaning (a status, a data series) are a separate named set in the token file, so changing the look never changes what they say.

## 3. ThemeData — assemble, correct, expose

```dart
ColorScheme _scheme(Brightness b) {
  final p = Palette.of(b);
  return ColorScheme(
    brightness: b,
    primary: p.ink, onPrimary: p.ground,
    primaryContainer: p.surface2, onPrimaryContainer: p.ink,
    secondary: p.ink, onSecondary: p.ground,
    secondaryContainer: p.surface2, onSecondaryContainer: p.ink,
    tertiary: p.ink, onTertiary: p.ground,
    tertiaryContainer: p.surface2, onTertiaryContainer: p.ink,
    error: p.danger, onError: p.onDanger,
    errorContainer: p.surface2, onErrorContainer: p.danger,
    surface: p.ground, onSurface: p.ink, onSurfaceVariant: p.inkMuted,
    surfaceDim: p.ground, surfaceBright: p.surface1,
    surfaceContainerLowest: p.surface1, surfaceContainerLow: p.surface1,
    surfaceContainer: p.surface1, surfaceContainerHigh: p.surface1,
    surfaceContainerHighest: p.surface2,
    outline: p.inkMuted, // Material writes text in it: the legible grey
    outlineVariant: p.line,
    inverseSurface: p.ink, onInverseSurface: p.ground, inversePrimary: p.ground,
    shadow: Colors.transparent, scrim: Colors.black, surfaceTint: Colors.transparent,
  );
}

ThemeData buildTheme(Brightness brightness) {
  final p = Palette.of(brightness);
  final hairline = BorderSide(color: p.line);
  final control = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(Radii.sm),
  );
  final card = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(Radii.md),
    side: hairline,
  );
  // Focus ring: 2 px wide, standing 2 px clear of the control.
  WidgetStateProperty<BorderSide?> ring([BorderSide? rest]) =>
      WidgetStateProperty.resolveWith((states) =>
          states.contains(WidgetState.focused)
              ? BorderSide(color: p.ink, width: 2, strokeAlign: 3)
              : rest);

  return ThemeData(
    colorScheme: _scheme(brightness),
    fontFamily: 'Inter',
    textTheme: _typeRamp,
    scaffoldBackgroundColor: p.ground,
    canvasColor: p.surface2, // a DropdownButton's list, which can have no border
    splashFactory: NoSplash.splashFactory,
    cardTheme: CardThemeData(color: p.surface1, elevation: 0, shape: card),
    dialogTheme: DialogThemeData(
      backgroundColor: p.surface1, elevation: 0, shape: card,
    ),
    popupMenuTheme: PopupMenuThemeData(
      color: p.surface1, elevation: 0, shape: control.copyWith(side: hairline),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(elevation: 0, shape: control)
          .copyWith(side: ring()),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(foregroundColor: p.ink, shape: control)
          .copyWith(side: ring(BorderSide(color: p.inkMuted))),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(foregroundColor: p.ink, shape: control)
          .copyWith(side: ring()),
    ),
    iconButtonTheme: IconButtonThemeData(
      style: ButtonStyle(
        shape: WidgetStatePropertyAll(control), side: ring(),
      ),
    ),
    inputDecorationTheme: InputDecorationThemeData(
      filled: true,
      fillColor: p.surface2,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(Radii.sm)),
    ),
    dividerTheme: DividerThemeData(color: p.line, thickness: 1, space: 1),
    listTileTheme: ListTileThemeData(
      selectedColor: p.ink, selectedTileColor: p.surface2, shape: control,
    ),
    visualDensity: VisualDensity.standard, // desktop: consider .comfortable
  );
}
```

Each Material component brings its own elevation and radius back. Correct every other one the app uses (menus, date picker, bottom sheet, snack bar, chips, segmented buttons) the same way.

Wire both into `MaterialApp` and let the OS choose:

```dart
MaterialApp.router(
  theme: buildTheme(Brightness.light),
  darkTheme: buildTheme(Brightness.dark),
  themeMode: ThemeMode.system, // dark is mandatory, not optional
  routerConfig: router,
);
```

## 4. The Material 3 anti-defaults (what makes stock M3 look like a demo)

Correct every one of these; each is an `AUDIT.md` line:

- **Generated colour.** Purple or not, a seeded scheme screams "untouched Flutter". Write the roles (§2).
- **Elevation soup.** Default cards float on shadow. Tell layers apart by a hairline or one step of surface; no shadows.
- **Over-rounding.** Some M3 components default to 20–28 px radii that look bubbly. Pull to `Radii`.
- **Tinted selection.** There is no accent, so the chosen one of a set is filled with `surface2`.
- **Ripple everywhere.** Pair every interactive surface with a **hover + focus-visible** state (see AUDIT) instead of the ripple.

## 5. The type ramp

**Inter for every word and number**, bundled as an asset (`InterVariable.ttf`, with its OFL licence beside it) so the look does not depend on the network or on what a PC has installed. A `TextPainter` in a `CustomPainter` inherits no theme: name the family there too.

Hierarchy comes from **size + weight + colour** (`onSurface` vs `onSurfaceVariant`), not from inventing sizes at call sites. Never hardcode `fontSize:` in a widget — if a role is missing, add it to the ramp.

```dart
TextStyle _step(double size, double line, FontWeight weight, [double em = 0]) =>
    TextStyle(
      fontFamily: 'Inter', fontSize: size, height: line / size,
      fontWeight: weight, letterSpacing: em * size,
      fontFeatures: const [FontFeature.tabularFigures()], // columns line up
    );

/// 12 · 14 · 16 · 20 · 28 · 40 · 64. Text 400, controls and titles 500, headings 600.
final _typeRamp = () {
  const text = FontWeight.w400, title = FontWeight.w500, head = FontWeight.w600;
  final h1 = _step(40, 44, head, -0.015), h2 = _step(28, 34, head, -0.01);
  final h3 = _step(20, 28, title);
  final control = _step(14, 20, title), label = _step(12, 16, title);
  return TextTheme(
    displayLarge: _step(64, 60, head, -0.02), displayMedium: h1, displaySmall: h1,
    headlineLarge: h2, headlineMedium: h2, headlineSmall: h3,
    titleLarge: h3, titleMedium: _step(16, 24, title), titleSmall: control,
    bodyLarge: _step(16, 24, text), bodyMedium: _step(14, 20, text),
    bodySmall: _step(12, 16, text),
    labelLarge: control, labelMedium: label, labelSmall: label,
  );
}();
```
