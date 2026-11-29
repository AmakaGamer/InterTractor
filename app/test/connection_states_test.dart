import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/screens/connection_screen.dart';
import 'package:rodi_vision/src/theme/rodi_theme.dart';

Widget _app(MockClient mock, {VoidCallback? onContinue}) => MaterialApp(
  theme: rodiLightTheme,
  home: ConnectionScreen(
    clientFactory: (url) => ApiClient(url, httpClient: mock),
    onContinue: onContinue == null ? null : (_) => onContinue(),
  ),
);

void main() {
  testWidgets('brand header, tagline and a single yellow primary', (t) async {
    await t.pumpWidget(
      _app(
        MockClient((_) async => http.Response('{}', 200)),
        onContinue: () {},
      ),
    );
    expect(find.text('RODI'), findsOneWidget);
    expect(find.text('Rodi Vision'), findsOneWidget);
    expect(find.byType(FilledButton), findsOneWidget);
    expect(find.widgetWithText(FilledButton, 'Continuar'), findsOneWidget);
  });

  testWidgets('server down shows an error banner with a hint, then recovers', (
    t,
  ) async {
    var up = false;
    final mock = MockClient((_) async {
      if (!up) throw Exception('down');
      return http.Response(
        '{"status":"ok","version":"0.1.0","mocks":false}',
        200,
      );
    });
    await t.pumpWidget(_app(mock));
    await t.tap(find.text('Comprobar conexión'));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('connectionError')), findsOneWidget);
    expect(find.textContaining('Revisa la dirección'), findsOneWidget);

    up = true;
    await t.tap(find.text('Comprobar conexión'));
    await t.pumpAndSettle();
    expect(find.byKey(const Key('connectionError')), findsNothing);
    expect(find.byKey(const Key('connectionOk')), findsOneWidget);
  });
}
