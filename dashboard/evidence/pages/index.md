---
title: Ladepunkte
---

```sql kpi
-- Kennzahl-Kacheln: Verlauf je Tag (Gesamt), neuester Tag zuerst, Veränderung zum Vortag
select
    kennzahl, statistik, datum, wert,
    wert / lag(wert) over (partition by kennzahl, statistik order by datum) - 1 as veraenderung
from mobilithek.v_ladepunkt
where zeitraum = 'Tag' and ladepunktart = 'Gesamt' and metrik = 'absolut'
order by datum desc
```

```sql kpi_anzahl
select * from ${kpi} where kennzahl = 'Anzahl' and statistik = 'Summe' order by datum desc
```

```sql kpi_leistung
select datum, wert / 1e6 as wert, veraenderung
from ${kpi} where kennzahl = 'Ladeleistung' and statistik = 'Summe' order by datum desc
```

```sql kpi_leistung_mittel
select * from ${kpi} where kennzahl = 'Ladeleistung' and statistik = 'Mittel je Ladepunkt' order by datum desc
```

```sql kpi_leistung_median
select * from ${kpi} where kennzahl = 'Ladeleistung' and statistik = 'Median je Ladepunkt' order by datum desc
```

<Grid cols=4>
  <BigValue data={kpi_anzahl} value=wert title="Ladepunkte" fmt="#,##0" sparkline=datum sparklineType=area comparison=veraenderung comparisonFmt="+0.00%;-0.00%" comparisonTitle="zum Vortag" />
  <BigValue data={kpi_leistung} value=wert title="Ladeleistung (GW)" fmt="#,##0.00" sparkline=datum sparklineType=area comparison=veraenderung comparisonFmt="+0.00%;-0.00%" comparisonTitle="zum Vortag" />
  <BigValue data={kpi_leistung_mittel} value=wert title="Mittlere Ladeleistung je Ladepunkt (kW)" fmt="#,##0.0" sparkline=datum sparklineType=area comparison=veraenderung comparisonFmt="+0.00%;-0.00%" comparisonTitle="zum Vortag" />
  <BigValue data={kpi_leistung_median} value=wert title="Median Ladeleistung je Ladepunkt (kW)" fmt="#,##0.0" sparkline=datum sparklineType=area comparison=veraenderung comparisonFmt="+0.00%;-0.00%" comparisonTitle="zum Vortag" />
</Grid>

```sql opt_ladepunktart
select ladepunktart, min(ladepunktart_sort) as sort
from mobilithek.v_ladepunkt
group by ladepunktart
```

```sql opt_kennzahl
select distinct kennzahl from mobilithek.v_ladepunkt
```

```sql opt_metrik
select distinct metrik from mobilithek.v_ladepunkt
```

<div class="flex flex-wrap gap-x-8 gap-y-2 items-end rounded-lg border border-base-300 bg-base-200 px-4 py-2 my-4">
  <ButtonGroup data={opt_ladepunktart} name=ladepunktart value=ladepunktart title="Ladepunktart" order=sort defaultValue="Gesamt" />
  <ButtonGroup data={opt_kennzahl} name=kennzahl value=kennzahl title="Kennzahl" defaultValue="Anzahl" />
  <ButtonGroup data={opt_metrik} name=metrik value=metrik title="Metrik" defaultValue="absolut" />
</div>

```sql auswahl
select *
from mobilithek.v_ladepunkt
where ladepunktart = '${inputs.ladepunktart}'
  and kennzahl     = '${inputs.kennzahl}'
  and metrik       = '${inputs.metrik}'
  and statistik    = 'Summe'
```

```sql verlauf
select datum, wert, einheit from ${auswahl} where zeitraum = 'Tag' order by datum
```

```sql ring
-- Aufteilung nach Ladepunktart (Summe, absolut; Anteile rechnet der Ring); bei Anzahl Rest = ohne Leistungsangabe
with s as (
    select ladepunktart, wert, ladepunktart_sort
    from mobilithek.v_ladepunkt
    where zeitraum = 'Gesamt'
      and kennzahl = '${inputs.kennzahl}' and metrik = 'absolut' and statistik = 'Summe'
)
select ladepunktart as name, wert as value, ladepunktart_sort as sort from s where ladepunktart <> 'Gesamt'
union all
select 'ohne Leistungsangabe', max(wert) filter (ladepunktart = 'Gesamt') - sum(wert) filter (ladepunktart <> 'Gesamt'), 9
from s
having max(wert) filter (ladepunktart = 'Gesamt') - sum(wert) filter (ladepunktart <> 'Gesamt') > 0.5
order by sort
```

<Grid cols=2>

<div>

<ECharts config={{
  title: {
    text: 'Bestand je Ladepunktart',
    subtext: inputs.kennzahl + ' · ' + inputs.metrik + (inputs.metrik === 'absolut' && inputs.kennzahl === 'Ladeleistung' ? ' (MW)' : ''),
    left: 0, textStyle: { fontSize: 14 }
  },
  tooltip: { trigger: 'item', formatter: (p) => p.name + ': ' + Math.round(p.value).toLocaleString('de-DE') + ' (' + p.percent.toLocaleString('de-DE') + ' %)' },
  legend: { bottom: 0 },
  color: ['#4e79a7', '#f28e2b', '#e15759', '#bab0ac'],
  series: [{
    type: 'pie',
    radius: ['45%', '72%'],
    center: ['50%', '52%'],
    avoidLabelOverlap: true,
    itemStyle: { borderColor: '#fff', borderWidth: 2 },
    label: {
      formatter: inputs.metrik === 'anteilig'
        ? (p) => p.name + '\n' + p.percent.toLocaleString('de-DE') + ' %'
        : inputs.kennzahl === 'Ladeleistung'
          ? (p) => p.name + '\n' + Math.round(p.value / 1000).toLocaleString('de-DE') + ' MW'
          : (p) => p.name + '\n' + Math.round(p.value).toLocaleString('de-DE')
    },
    data: [...ring]
  }]
}} />

</div>

<LineChart
  data={verlauf}
  x=datum
  y=wert
  title="Verlauf je Tag: {inputs.ladepunktart}"
  subtitle="{inputs.kennzahl} · {inputs.metrik} · {verlauf[0]?.einheit ?? ''}"
  yFmt="#,##0"
  markers=true
  step=false
/>

</Grid>

<p class="text-xs text-base-content-muted mt-4">
NLP bis 22 kW, SLP über 22 bis 149 kW, HPC ab 150 kW. Ladepunkte ohne Leistungsangabe zählen nur in Gesamt.
Daten: Mobilithek, Stand des letzten Exports.
</p>
