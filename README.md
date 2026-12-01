# Quant Trading Agent

Dashboard de análisis de mercado en Streamlit. Solo análisis: no ejecuta órdenes y no es asesoría financiera.

## Vistas
- **Análisis de activo**: ficha de un ticker con precio, rango de 52 semanas, tendencia (medias de 50 y 200
  días), RSI, volatilidad, valuación (P/E, P/E futuro, P/B) y posicionamiento en opciones (put/call, max pain,
  muros, gamma estimada y sesgo a corto, mediano y largo plazo).
- **S&P 500 · caídas**: acciones del S&P 500 que cayeron X% desde su máximo histórico, por sector y con su
  valoración (barata / neutral / cara según el P/E).
- **Fundamentales**: ficha de una empresa. Cuadros de Fundamentales (crecimiento anterior / futuro) y Valuación
  (múltiplos / expectativas), gráfico de precio, y gráficos de Negocio, Valuación y KPI (trimestral o anual, con
  estimados, crecimiento y ajuste por compensación en acciones). El botón "Ver detalle completo" abre Métricas,
  Estimados (EPS estimado vs. real) y Resultados.
- **Calculadora de crecimiento**: proyecta el precio de una acción a partir del EPS (años, crecimiento y P/E futuro).
  Modo Avanzado: margen de seguridad, dilución, recompras, dividendos, crecimiento distinto por año, estimados de
  analistas y 3 escenarios con probabilidades. Las proyecciones guardadas van a `data/projections.json`.
- **Flujo de dinero**: compara acciones, bonos, materias primas, cripto y efectivo (rendimiento por plazo, presión de
  compra/venta con el Chaikin Money Flow, rotación entre clases, sectores y señales de apetito de riesgo). No son
  flujos reales de fondos: son señales de precio y volumen.
- **Tasas de interés (Fed)**: probabilidad implícita de alza o recorte en la próxima reunión, con semáforo.
- **Macroeconomía**: inflación, empleo, PIB, tasas, VIX, dólar y petróleo de EE. UU. (FRED), con explicaciones.

## Uso
```
pip install -r requirements-dev.txt
python -m streamlit run app.py
```

Ejecuta el comando desde la carpeta del proyecto (ahí está `.streamlit/config.toml` con el tema oscuro). Si cambias
archivos de `quant/`, `views/` o `ui/`, o la configuración, detén el servidor (Ctrl+C) y vuelve a iniciarlo.

```
python -m pytest
python -m ruff check .
```

## Estructura
- `app.py`: navegación. `views/`: una vista por archivo. `ui/`: paleta y textos compartidos.
- `quant/`: lógica sin dependencia de Streamlit (`technicals`, `valuation`, `options`, `rates`, `screener`,
  `data`). Umbrales, horizontes y fechas de la Fed en `quant/config.py`.
- `tests/`: tests sin red (los servicios externos se simulan).

## Fuentes de datos
Yahoo Finance (precios, fundamentales, futuros de fondos federales), Cboe (opciones, con retraso; Yahoo como respaldo), SEC EDGAR (ingresos y EPS históricos), FRED (macro y tasa efectiva) y
Wikipedia (lista del S&P 500). Los datos pueden tener retraso o huecos.

## Mantenimiento
- Añade las fechas de las reuniones de la Fed del año siguiente en `FOMC_DATES` (`quant/config.py`);
  sin ellas la vista de tasas avisa de que no hay reuniones cargadas.
- Los umbrales de P/E (barata/cara) y de los semáforos son reglas prácticas, no estándares: ajústalos en
  `quant/config.py`.
