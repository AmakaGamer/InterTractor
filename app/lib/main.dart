import 'package:flutter/material.dart';

import 'src/screens/connection_screen.dart';

void main() => runApp(const RodiVisionApp());

class RodiVisionApp extends StatelessWidget {
  const RodiVisionApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Rodi Vision',
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFFF5C400)),
        useMaterial3: true,
      ),
      home: const ConnectionScreen(),
    );
  }
}
