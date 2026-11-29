import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:rodi_vision/main.dart';
import 'package:rodi_vision/src/api/api_client.dart';
import 'package:rodi_vision/src/models/models.dart';
import 'package:rodi_vision/src/screens/vehicle_screen.dart';
import 'package:rodi_vision/src/state/inspection_controller.dart';
import 'package:rodi_vision/src/state/upload_queue.dart';
import 'package:rodi_vision/src/widgets/tyre_loader.dart';

import 'fakes/fake_capture_service.dart';
import 'fakes/fake_queue_store.dart';
import 'fakes/fake_rodi_api.dart';

void main() {
  testWidgets('empty form creates the inspection without a vehicle', (
    tester,
  ) async {
    final api = FakeRodiApi();
    Inspection? started;
    await tester.pumpWidget(
      MaterialApp(
        home: VehicleScreen(api: api, onStarted: (i) => started = i),
      ),
    );

    expect(find.text('¿Qué coche entra?'), findsOneWidget);
    expect(find.text('Saltar'), findsOneWidget);
    expect(find.text('Empezar inspección'), findsOneWidget);
    await tester.tap(find.byKey(const Key('vehicleSkip')));
    await tester.pumpAndSettle();

    expect(api.calls, ['createInspection']);
    expect(api.inspection.vehicle.isEmpty, isTrue);
    expect(started?.inspectionId, 'insp-1');
  });

  testWidgets(
    'filled form sends the vehicle and double tap creates one inspection',
    (tester) async {
      final api = FakeRodiApi(latency: const Duration(milliseconds: 50));
      var starts = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: VehicleScreen(api: api, onStarted: (_) => starts++),
        ),
      );

      await tester.enterText(find.byType(TextField).first, '1234abc');
      await tester.pump();
      // The plate is an EU plate: what is typed shows in capitals.
      expect(find.text('1234ABC'), findsOneWidget);
      expect(find.text('E'), findsOneWidget);
      expect(find.text('Empezar inspección'), findsOneWidget);

      await tester.tap(find.byType(FilledButton));
      await tester.pump();
      await tester.tap(find.byType(FilledButton), warnIfMissed: false);
      await tester.pump(const Duration(milliseconds: 100));
      await tester.pumpAndSettle();

      expect(api.calls, ['createInspection']);
      expect(api.inspection.vehicle.plate, '1234ABC');
      expect(starts, 1);
    },
  );

  testWidgets('API error shows a Spanish message and allows retry', (
    tester,
  ) async {
    final api = FakeRodiApi()
      ..failNext([
        const ApiException(
          'No hay conexión con el servidor. Comprueba la red.',
          retryable: true,
        ),
      ]);
    var starts = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: VehicleScreen(api: api, onStarted: (_) => starts++),
      ),
    );

    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();

    expect(find.textContaining('No hay conexión'), findsOneWidget);
    expect(find.byIcon(Icons.error), findsOneWidget);
    expect(starts, 0);

    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
    expect(starts, 1);
    expect(find.byIcon(Icons.error), findsNothing);
  });

  testWidgets('unexpected exception shows the generic Spanish message', (
    tester,
  ) async {
    final api = _ThrowingApi();
    await tester.pumpWidget(
      MaterialApp(
        home: VehicleScreen(api: api, onStarted: (_) {}),
      ),
    );

    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();

    expect(find.text('Algo ha fallado. Inténtalo de nuevo.'), findsOneWidget);
  });

  testWidgets('Saltar ignores what was typed and sends no vehicle', (
    tester,
  ) async {
    final api = FakeRodiApi();
    await tester.pumpWidget(
      MaterialApp(
        home: VehicleScreen(api: api, onStarted: (_) {}),
      ),
    );
    await tester.enterText(find.byType(TextField).first, '9999zzz');
    await tester.pump();
    await tester.tap(find.byKey(const Key('vehicleSkip')));
    await tester.pumpAndSettle();
    expect(api.calls, ['createInspection']);
    expect(api.inspection.vehicle.isEmpty, isTrue);
  });

  testWidgets('while creating, both actions are disabled and the wheel shows', (
    tester,
  ) async {
    final api = FakeRodiApi(latency: const Duration(milliseconds: 50));
    await tester.pumpWidget(
      MaterialApp(
        home: VehicleScreen(api: api, onStarted: (_) {}),
      ),
    );
    await tester.tap(find.byKey(const Key('vehicleStart')));
    await tester.pump();
    expect(find.byType(TyreLoader), findsOneWidget);
    expect(
      tester
          .widget<ButtonStyleButton>(find.byKey(const Key('vehicleSkip')))
          .onPressed,
      isNull,
    );
    expect(
      tester
          .widget<ButtonStyleButton>(find.byKey(const Key('vehicleStart')))
          .onPressed,
      isNull,
    );
    await tester.pumpAndSettle();
    expect(find.byType(TyreLoader), findsNothing);
  });

  testWidgets(
    'app flow: Continuar opens the vehicle screen and then the capture screen',
    (tester) async {
      final api = FakeRodiApi();
      await tester.pumpWidget(
        RodiVisionApp(
          apiFactory: (_) => api,
          controllerFactory: (a) async => InspectionController(
            api: a,
            queue: UploadQueue(api: a, store: FakeQueueStore()),
            capture: FakeCaptureService(),
            imageProcessor: FakeImageProcessor(),
          ),
        ),
      );

      await tester.tap(find.text('Continuar'));
      await tester.pumpAndSettle();
      expect(find.text('Vehículo'), findsOneWidget);

      await tester.tap(find.byKey(const Key('vehicleSkip')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('shutter')), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    },
  );
}

class _ThrowingApi extends FakeRodiApi {
  @override
  Future<Inspection> createInspection({Vehicle? vehicle}) async =>
      throw const FormatException('boom');
}
