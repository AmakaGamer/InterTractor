import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/screens/connection_screen.dart';

Widget _app(MockClient mock) => MaterialApp(
  home: ConnectionScreen(
    clientFactory: (url) => ApiClient(url, httpClient: mock),
  ),
);

void main() {
  testWidgets('shows connected status when /health answers ok', (tester) async {
    final mock = MockClient((request) async {
      expect(request.url.path, '/health');
      return http.Response(
        '{"status":"ok","version":"0.1.0","mocks":true}',
        200,
      );
    });
    await tester.pumpWidget(_app(mock));

    await tester.tap(find.text('Comprobar conexión'));
    await tester.pumpAndSettle();

    expect(find.textContaining('Conectado'), findsOneWidget);
    expect(find.textContaining('datos de prueba'), findsOneWidget);
    expect(find.byKey(const Key('connectionOk')), findsOneWidget);
  });

  testWidgets('shows a readable error when the server is unreachable', (
    tester,
  ) async {
    final mock = MockClient((_) async => throw const SocketLikeException());
    await tester.pumpWidget(_app(mock));

    await tester.tap(find.text('Comprobar conexión'));
    await tester.pumpAndSettle();

    expect(find.textContaining('No se puede conectar'), findsOneWidget);
    expect(find.byIcon(Icons.error), findsOneWidget);
  });

  test('trailing slashes in the base URL are ignored', () {
    expect(
      ApiClient('http://10.0.0.2:8000/ ').baseUri.toString(),
      'http://10.0.0.2:8000',
    );
  });
}

class SocketLikeException implements Exception {
  const SocketLikeException();
}
