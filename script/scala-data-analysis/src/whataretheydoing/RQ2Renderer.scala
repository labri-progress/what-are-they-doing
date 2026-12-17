package whataretheydoing

import de.rmgk.delay.Sync
import whataretheydoing.CommitProcessing.{aggregateCommitData, allCommitDetailsBySha1, commitSignals}
import whataretheydoing.DataAnalysis.*
import whataretheydoing.HeuristicMatcher.heuristicsByAgent
import whataretheydoing.SVGGraphLib.*

import java.nio.file.Files
import java.time.LocalDate

object RQ2Renderer {
  private val commitTypeOrder: Vector[String] =
    CommitType.values.toVector.sortBy(_.ordinal).map(_.toString.toLowerCase)

  private val commitTypeColors: Map[String, String] = Map(
    CommitType.Build    -> "#4d908e",
    CommitType.Chore    -> "#adb5bd",
    CommitType.Ci       -> "#277da1",
    CommitType.Docs     -> "#577590",
    CommitType.Feat     -> "#e76f51",
    CommitType.Fix      -> "#f4a261",
    CommitType.Perf     -> "#43aa8b",
    CommitType.Refactor -> "#2a9d8f",
    CommitType.Revert   -> "#6c757d",
    CommitType.Style    -> "#90be6d",
    CommitType.Test     -> "#9b5de5",
    CommitType.Unknown  -> "#e9ecef"
  ).map((k, v) => k.toString.toLowerCase -> v)

  private val agentColorOrder = Vector(
    "claude_code",
    "cursor",
    "copilot",
    "codex",
    "aider",
    "devin",
    "opencode",
    "windsurf",
    "amp",
    "pi",
    "gemini",
    "qwen_code",
    "roo_code",
    "sweep",
    "multi agent",
    "no signal"
  )

  private val agentColors: Map[String, String] = Map(
    "claude_code" -> "#e76f51",
    "cursor"      -> "#2a9d8f",
    "copilot"     -> "#264653",
    "codex"       -> "#f4a261",
    "aider"       -> "#9b5de5",
    "devin"       -> "#00bbf9",
    "opencode"    -> "#fee440",
    "windsurf"    -> "#00f5d4",
    "amp"         -> "#577590",
    "pi"          -> "#e83e8c",
    "gemini"      -> "#4285f4",
    "qwen_code"   -> "#43aa8b",
    "roo_code"    -> "#90be6d",
    "sweep"       -> "#fa5252",
    "multi agent" -> "#c77dff",
    "no signal"   -> "#e9ecef"
  )

  private val developerPalette: Vector[String] = Vector(
    "#e76f51",
    "#2a9d8f",
    "#264653",
    "#f4a261",
    "#9b5de5",
    "#00bbf9",
    "#43aa8b",
    "#577590",
    "#90be6d",
    "#c77dff"
  )

  private def developerColors(labels: Vector[String]): Map[String, String] =
    labels.zipWithIndex.map { case (label, index) =>
      label -> developerPalette(index % developerPalette.size)
    }.toMap

  private def defaultLines(data: TimeSeriesData): Vector[LineSeries] =
    Vector(
      LineSeries("total commits", "#343a40", "6 4", "#343a40", data.totalCommits)
    )

  private def commitsForDeveloper(handle: String)
      : Vector[(commit: CommitEntry, detail: CommitDetail, classification: ClassifiedCommit)] =
    aggregateCommitData.iterator
      .filter(_.dev == handle)
      .flatMap { case (_, _, _, snapshot) =>
        snapshot.days.iterator.flatMap { case (_, dayData) =>
          dayData.commits.iterator.flatMap { commit =>
            allCommitDetailsBySha1.get(commit.sha)
          }
        }
      }
      .toVector

  private def commitAgentBucket(entry: (commit: CommitEntry, detail: CommitDetail, classification: ClassifiedCommit))
      : String = {
    val agents = entry.classification.agents
    if agents.isEmpty then "no signal"
    else if agents.size > 1 then "multi agent"
    else agents.head
  }

  private def toBoxPlotStats(
      label: String,
      commits: Vector[(commit: CommitEntry, detail: CommitDetail, classification: ClassifiedCommit)]
  ): BoxPlotStats = {
    val stats = summarizeLinesChanged(commits)
    BoxPlotStats(
      label = label,
      count = stats.count,
      min = stats.min,
      q1 = stats.q1,
      median = stats.median,
      q3 = stats.q3,
      max = stats.max,
      whiskerLow = stats.whiskerLow,
      whiskerHigh = stats.whiskerHigh,
      mean = stats.mean,
      outliers = stats.outliers.map(_.toDouble)
    )
  }

  private def boxPlotStatsByDeveloper: Vector[BoxPlotStats] =
    trackedHandles.toVector.sorted.flatMap { handle =>
      val commits = commitsForDeveloper(handle)
      if commits.nonEmpty then Some(toBoxPlotStats(handle.stripPrefix("@"), commits)) else None
    }

  private def boxPlotStatsByAgent: Vector[BoxPlotStats] =
    agentColorOrder.flatMap { agent =>
      val bucket = allCommitDetailsBySha1.valuesIterator.filter(entry => commitAgentBucket(entry) == agent).toVector
      if bucket.nonEmpty then Some(toBoxPlotStats(agent, bucket)) else None
    }

  private def boxPlotStatsByDeveloperWeek(handle: String): Vector[BoxPlotStats] =
    aggregateCommitData.iterator
      .filter(_.dev == handle)
      .flatMap { case (_, _, _, snapshot) =>
        snapshot.days.iterator.flatMap { case (day, dayData) =>
          val week = weekStart(day)
          dayData.commits.iterator.flatMap { commit =>
            allCommitDetailsBySha1.get(commit.sha).map(entry => week -> entry)
          }
        }
      }
      .toVector
      .groupBy(_._1)
      .toVector
      .sortBy(_._1)
      .map { case (week, rows) =>
        toBoxPlotStats(week.toString, rows.map(_._2))
      }

  private def commitTypeSeriesForAgent(agent: String): TimeSeriesData = {
    val countsByWeekType: Map[(LocalDate, CommitType), Int] =
      aggregateCommitData.iterator
        .flatMap { case (_, _, _, snapshot) =>
          snapshot.days.iterator.flatMap { case (day, dayData) =>
            val week = weekStart(day)
            dayData.commits.iterator.flatMap { commit =>
              commitSignals(commit.sha).toVector.flatMap { classified =>
                if classified.agents.contains(agent) then
                    Vector(((week, classified.commitType), 1))
                else Vector.empty
              }
            }
          }
        }
        .toVector
        .groupMapReduce(_._1)(_._2)(_ + _)

    val weekKeys = countsByWeekType.keysIterator.map(_._1).toVector.distinct.sorted
    val points = weekKeys.map { week =>
      StackedBarPoint(
        xLabel = week.toString,
        values = countsByWeekType.collect {
          case ((w, commitType), count) if w == week => commitType.toString.toLowerCase -> count
        }
      )
    }.toVector
    val totals = points.map(_.values.values.sum)
    // Align to the shared observation window so every harness panel uses the same
    // week axis as the agent-use figure.
    alignToTimeline(weekKeys, points, totals, totals)
  }

  /** Harnesses with at least this many commits over the window get their own bar segment. */
  private val agentSignificanceThreshold = 50

  private val trendColor    = "#4d9fd6"
  private val collapseColor = "#4a00e0"
  private val overlayWidth  = 5.5
  private val plottedCollapses = 3

  /** Legend entries shared by every agent-use subplot. */
  private def agentUseLegendSeries: Vector[LineSeries] =
    Vector(
      LineSeries("total commits", "#343a40", "6 4", "#343a40", Vector(1)),
      LineSeries("Theil-Sen trend", trendColor, "none", trendColor, Vector(1), overlayWidth, "none"),
      LineSeries(s"top $plottedCollapses collapses", collapseColor, "none", collapseColor, Vector(1), overlayWidth, "ends")
    )

  /** Weeks of the shared timeline that lie entirely inside the collection
    * window. The window closes on a Thursday, so the last slot covers four days
    * and would read as a drop the data does not support; trend and collapses
    * are computed without it, as in `script/explore-window-trend.py`. */
  private lazy val fullTimelineWeeks: Int =
    timelineWeeks.count(week => !week.plusDays(6).isAfter(LocalDate.of(2026, 4, 30)))

  private def median(values: Vector[Double]): Double = {
    val sorted = values.sorted
    val n      = sorted.size
    if n % 2 == 1 then sorted(n / 2) else (sorted(n / 2 - 1) + sorted(n / 2)) / 2.0
  }

  /** Theil-Sen trend and the largest collapses of one developer's weekly totals,
    * over their own active span: from the first week with commits to the last
    * full week of the window. The trend is the median of all pairwise slopes,
    * placed through the median residual. A collapse is a maximal run of
    * strictly decreasing weeks, ranked by peak-to-valley drop, ties broken by
    * the longer run. */
  private def trendOverlays(totals: Vector[Int]): Vector[OverlaySegment] = {
    val first = totals.indexWhere(_ > 0)
    if first < 0 then Vector.empty
    else
      val last   = fullTimelineWeeks - 1
      val xs     = (first to last).toVector
      val values = xs.map(totals(_).toDouble)
      val slopes = for
        i <- xs.indices
        j <- (i + 1) until xs.size
      yield (values(j) - values(i)) / (xs(j) - xs(i))
      val beta  = if slopes.isEmpty then 0.0 else median(slopes.toVector)
      val alpha = median(xs.indices.map(i => values(i) - beta * xs(i)).toVector)
      val xLo   = first - 0.5
      val xHi   = last + 0.5
      val trend = OverlaySegment(xLo, alpha + beta * xLo, xHi, alpha + beta * xHi, trendColor, overlayWidth)

      val runs = Vector.newBuilder[(Int, Int)]
      var i    = first
      while i < last do
        if totals(i) > totals(i + 1) then
          var j = i
          while j < last && totals(j) > totals(j + 1) do j += 1
          runs += ((i, j))
          i = j
        else i += 1
      val collapses = runs.result()
        .sortBy((a, b) => (-(totals(a) - totals(b)), -(b - a)))
        .take(plottedCollapses)
        .map((a, b) => OverlaySegment(a, totals(a), b, totals(b), collapseColor, overlayWidth, endMarkers = true))

      trend +: collapses
  }

  private def weeklyPlotSyncs(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("agent-use"))

    val handles = trackedHandles.toVector.sorted

    // Compute the set of harnesses that are significant for at least one developer so
    // that the shared legend lists exactly the entries that appear in the subplots.
    val significantAgents: Set[String] =
      handles.iterator
        .flatMap { handle =>
          agentSeriesForDeveloper(handle).points.iterator.flatMap(_.values)
        }
        .toVector
        .groupMapReduce(_._1)(_._2)(_ + _)
        .filter(_._2 >= agentSignificanceThreshold)
        .keySet

    val legend = Sync {
      val legendPath = GlobalPaths.outputPath.resolve("agent-use").resolve("rq2-agent-use-legend.svg")
      val legendAgents = agentColorOrder.filter(significantAgents.contains)
      val entryCount   = legendAgents.size + agentUseLegendSeries.size
      writeSvgAndConvertToPdf(
        legendPath,
        renderSharedLegendSvg(
          legendAgents,
          agentColors,
          agentUseLegendSeries,
          columns = entryCount,
          fontSize = 29,
          entryHeight = 42.0,
          padding = 2.0,
          hatchLabel = Some("no data"),
          splitRows = true,
          symbolFontSize = 36,
          entryGapFactor = 1.7
        )
      )
      println(s"Wrote agent-use legend to $legendPath")
    }

    val plots = handles.map { handle =>
      Sync {
        val data = agentSeriesForDeveloper(handle)
        if data.points.exists(_.values.nonEmpty) then
            val agentTotals =
              data.points.iterator.flatMap(_.values).toVector.groupMapReduce(_._1)(_._2)(_ + _)
            val activeAgents = agentTotals.filter(_._2 >= agentSignificanceThreshold).keySet

            val points = data.points.map { pt =>
              pt.copy(values = pt.values.filter((k, _) => activeAgents.contains(k)))
            }

            val gap = leadingGapWeeks(data)

            val outputFile = GlobalPaths.outputPath.resolve("agent-use").resolve(s"rq2-agent-use-$handle.svg")
            writeSvgAndConvertToPdf(
              outputFile,
              renderStackedTimeSeriesSvg(
                "",
                points,
                agentColorOrder,
                agentColors,
                "Top agent",
                defaultLines(data),
                yAxisLabel = "Commits",
                xAxisLabel = "Calendar week",
                showLegend = false,
                leadingGapPoints = gap,
                width = 640,
                height = 700,
                bottomMargin = 175,
                labelFontSize = 34,
                axisFontSize = 30,
                axisTitleFontSize = 32,
                overlays = trendOverlays(data.totalCommits)
              )
            )
            println(s"Wrote agent-use SVG for @$handle to $outputFile")
      }
    }

    legend +: plots
  }

  def makeRq2CommitTypeSvgs(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("commit-types"))

    trackedHandles.toVector.map { handle =>
      Sync {
        val data = commitTypeSeriesForDeveloper(handle)
        if data.points.nonEmpty then
            val svgPath = GlobalPaths.outputPath.resolve("commit-types").resolve(s"commit-types-$handle.svg")
            writeSvgAndConvertToPdf(
              svgPath,
              renderStackedTimeSeriesSvg(
                s"Commit Types Over Time — @$handle",
                data.points,
                commitTypeOrder,
                commitTypeColors,
                "Top type",
                defaultLines(data)
              )
            )
            println(s"Wrote commit-type SVG for @$handle to $svgPath")
      }
    }
  }

  def commitTypePerAgentSyncs(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("commit-types"))

    val agentCommitCounts: Map[String, Int] =
      CommitProcessing.allCommitDetailsBySha1.valuesIterator
        .flatMap(entry => entry.classification.agents)
        .toVector
        .groupMapReduce(identity)(_ => 1)(_ + _)

    // Same panel set and ordering as the agent-use figure: harnesses above the
    // significance threshold, alphabetically.
    val significantAgents = heuristicsByAgent.keys.toVector.sorted
      .filter(agent => agentCommitCounts.getOrElse(agent, 0) >= agentSignificanceThreshold)

    val legendSync = Sync {
      val svgPath = GlobalPaths.outputPath.resolve("commit-types").resolve("commit-types-legend.svg")
      writeSvgAndConvertToPdf(
        svgPath,
        renderSharedLegendSvg(
          commitTypeOrder,
          commitTypeColors,
          Vector.empty,
          columns = 9,
          fontSize = 36,
          entryHeight = 42.0,
          padding = 2.0,
          hatchLabel = Some("no data"),
          splitRows = false
        )
      )
      println(s"Wrote commit-types legend SVG to $svgPath")
    }

    val agentSyncs = significantAgents.map { agent =>
      Sync {
        val data = commitTypeSeriesForAgent(agent)
        if data.points.exists(_.values.nonEmpty) && activeStackKeys(data.points, commitTypeOrder).nonEmpty then
            val svgPath = GlobalPaths.outputPath.resolve("commit-types").resolve(s"commit-types-agent-$agent.svg")
            writeSvgAndConvertToPdf(
              svgPath,
              renderStackedTimeSeriesSvg(
                "",
                data.points,
                commitTypeOrder,
                commitTypeColors,
                "Top type",
                Vector.empty,
                yAxisLabel = "Commits",
                xAxisLabel = "Calendar week",
                totalLabel = "Commits with a Conventional Commit type",
                showLegend = false,
                leadingGapPoints = leadingGapWeeks(data),
                width = 640,
                height = 470,
                bottomMargin = 175,
                labelFontSize = 34,
                axisFontSize = 30,
                axisTitleFontSize = 32
              )
            )
            println(s"Wrote commit-type-by-agent SVG for $agent to $svgPath")
      }
    }

    legendSync +: agentSyncs
  }

  @main def makeRq2CommitTypePerAgentSvgs(): Unit = {
    commitTypePerAgentSyncs().foreach(_.run(using ()))
  }

  def makeRq2LinesChangedWeeklyStackedSvgs(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("lines-changed"))

    trackedHandles.toVector.sorted.map { handle =>
      Sync {
        val data = linesChangedByAgentSeriesForDeveloper.getOrElse(
          handle,
          TimeSeriesData(Vector.empty, Vector.empty, Vector.empty)
        )
        if data.points.nonEmpty && activeStackKeys(data.points, agentColorOrder).nonEmpty then
            val svgPath = GlobalPaths.outputPath.resolve("lines-changed").resolve(s"lines-changed-weekly-agents-$handle.svg")
            writeSvgAndConvertToPdf(
              svgPath,
              renderStackedTimeSeriesSvg(
                s"Lines Changed by Agent Over Time — @$handle",
                data.points,
                agentColorOrder,
                agentColors,
                "Top agent",
                Vector.empty,
                yAxisLabel = "Lines changed",
                xAxisLabel = "Week",
                totalLabel = "Total lines changed"
              )
            )
            println(s"Wrote weekly lines-changed-by-agent SVG for @$handle to $svgPath")
      }
    }
  }

  private def writeLinesChangedVariants(
      stem: String,
      title: String,
      stats: Vector[BoxPlotStats],
      fillByLabel: Map[String, String],
      strokeByLabel: Map[String, String]
  ): Unit = {
    val variants = Vector(
      ("-outlier-suppressed", s"$title (Outliers Suppressed)", BoxPlotScale.Linear, true),
      ("-logscale", s"$title (Log Scale)", BoxPlotScale.Log10, false)
    )

    variants.foreach { case (suffix, variantTitle, scale, suppressOutliers) =>
      val svgPath = GlobalPaths.outputPath.resolve("lines-changed").resolve(s"$stem$suffix.svg")
      writeSvgAndConvertToPdf(
        svgPath,
        renderBoxPlotSvg(
          title = variantTitle,
          yLabel = "Lines changed per commit",
          stats = stats,
          fillByLabel = fillByLabel,
          strokeByLabel = strokeByLabel,
          scale = scale,
          suppressOutliers = suppressOutliers
        )
      )
      println(s"Wrote $svgPath")
    }
  }

  def makeRq2LinesChangedBoxplots(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("lines-changed"))

    val byDeveloper      = boxPlotStatsByDeveloper
    val byDeveloperSyncs =
      if byDeveloper.nonEmpty then
          val colors = developerColors(byDeveloper.map(_.label))
          Seq(
            Sync(writeLinesChangedVariants(
              stem = "lines-changed-by-developer",
              title = "Lines Changed by Developer",
              stats = byDeveloper,
              fillByLabel = colors,
              strokeByLabel = colors
            ))
          )
      else Seq.empty

    val byAgent      = boxPlotStatsByAgent
    val byAgentSyncs =
      if byAgent.nonEmpty then
          Seq(
            Sync(writeLinesChangedVariants(
              stem = "lines-changed-by-agent",
              title = "Lines Changed by Agent Bucket",
              stats = byAgent,
              fillByLabel = agentColors,
              strokeByLabel = agentColors
            ))
          )
      else Seq.empty

    val byWeekSyncs = trackedHandles.toVector.sorted.map { handle =>
      Sync {
        val byWeek = boxPlotStatsByDeveloperWeek(handle)
        if byWeek.nonEmpty then
            val colors = developerColors(byWeek.map(_.label))
            writeLinesChangedVariants(
              stem = s"lines-changed-by-week-$handle",
              title = s"Lines Changed by Week — @$handle",
              stats = byWeek,
              fillByLabel = colors,
              strokeByLabel = colors
            )
      }
    }

    byDeveloperSyncs ++ byAgentSyncs ++ byWeekSyncs
  }

  private def agentsByCommitTypeSyncs(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("agents-by-commit-type"))
    Files.createDirectories(GlobalPaths.outputPath.resolve("agents-by-commit-type").resolve("per-developer"))

    val commitTypeColumns = CommitType.values.toVector.sortBy(_.ordinal)

    // Reorganize: developer → commit_type → agent → count
    val byDevByTypeByAgent: Map[String, Map[CommitType, Map[String, Int]]] =
      taskTypeCounts.toVector
        .flatMap { case ((developer, agent), typeCounts) =>
          typeCounts.toVector.map { case (ct, count) => (developer, ct, agent, count) }
        }
        .groupBy(_._1)
        .view.mapValues { entries =>
          entries.groupBy(_._2)
            .view.mapValues(ctEntries => ctEntries.map(e => e._3 -> e._4).toMap)
            .toMap
        }.toMap

    val developers = byDevByTypeByAgent.keys.toVector.sorted

    // One percentage-stacked SVG per developer: x=commit_type, stacked by agent
    val perDevSyncs: Vector[Sync[Any, Unit]] = developers.map { developer =>
      Sync {
        val typeMap = byDevByTypeByAgent.getOrElse(developer, Map.empty)
        val points: Vector[StackedBarPoint] = commitTypeColumns.flatMap { ct =>
          val agentCounts = typeMap.getOrElse(ct, Map.empty)
          if agentCounts.isEmpty then None
          else Some(StackedBarPoint(xLabel = ct.toString.toLowerCase, values = agentCounts))
        }.toVector

        if points.nonEmpty then
          val countPerType = points.map(p => p.values.values.sum)
          val svgPath = GlobalPaths.outputPath.resolve("agents-by-commit-type").resolve("per-developer").resolve(s"$developer.svg")
          writeSvgAndConvertToPdf(
            svgPath,
            renderPercentageStackedWithCountLineSvg(
              s"Agent Distribution by Task — $developer",
              points,
              agentColorOrder,
              agentColors,
              countPerType,
              yRightLabel = "Commits",
              xAxisLabel = "Task"
            )
          )
          println(s"Wrote agents-by-commit-type SVG for $developer to $svgPath")
      }
    }

    // Aggregate total: overall agent distribution across all types
    val agentTypeCounts: Map[String, Map[CommitType, Int]] = taskTypeCounts
      .groupMapReduce((k, _) => k.agent)((_, v) => v) { (a, b) =>
        commitTypeColumns.map(ct => ct -> (a.getOrElse(ct, 0) + b.getOrElse(ct, 0))).toMap
      }

    val totalSync: Sync[Any, Unit] = Sync {
      val points: Vector[StackedBarPoint] = agentColorOrder.flatMap { agent =>
        val count = commitTypeColumns.map(ct => agentTypeCounts.getOrElse(agent, Map.empty).getOrElse(ct, 0)).sum
        if count > 0 then Some(StackedBarPoint(xLabel = agent, values = Map(agent -> count)))
        else None
      }.toVector

      if points.nonEmpty then
        val svgPath = GlobalPaths.outputPath.resolve("agents-by-commit-type").resolve("agents-by-commit-type-total.svg")
        writeSvgAndConvertToPdf(
          svgPath,
          renderStackedTimeSeriesSvg(
            "Commits by Agent — all types",
            points,
            agentColorOrder,
            agentColors,
            "Top agent",
            Vector.empty,
            xAxisLabel = "Agent"
          )
        )
        println(s"Wrote agents-by-commit-type SVG for total to $svgPath")

        val taskAgentPoints: Vector[StackedBarPoint] = commitTypeColumns.flatMap { commitType =>
          val agentCounts = agentColorOrder.flatMap { agent =>
            val count = agentTypeCounts.getOrElse(agent, Map.empty).getOrElse(commitType, 0)
            if count > 0 then Some(agent -> count) else None
          }.toMap
          if agentCounts.nonEmpty then Some(StackedBarPoint(commitType.toString.toLowerCase, agentCounts)) else None
        }

        val svgPathByTask = GlobalPaths.outputPath.resolve("agents-by-commit-type").resolve("agents-by-commit-type-percentage.svg")
        writeSvgAndConvertToPdf(
          svgPathByTask,
          renderPercentageStackedWithCountLineSvg(
            "Agent Harness Distribution by Task",
            taskAgentPoints,
            agentColorOrder,
            agentColors,
            taskAgentPoints.map(_.values.values.sum),
            yRightLabel = "Total commits",
            xAxisLabel = "Task"
          )
        )
        println(s"Wrote agents-by-commit-type-percentage SVG to $svgPathByTask")
    }

    perDevSyncs :+ totalSync
  }

  @main def makeAgentsByCommitTypeSvgs(): Unit = {
    agentsByCommitTypeSyncs().foreach(_.run(using ()))
  }

  private def agentShareWeeklyPlotSyncs(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("agent-share"))
    val handles = trackedHandles.toVector.sorted

    // Harnesses with at least the significance threshold worth of commits, matching
    // the agent-use figure so both shared legends stay single-row and comparable.
    val significantAgents: Set[String] =
      handles.iterator
        .flatMap(handle => agentSeriesForDeveloper(handle).points.iterator.flatMap(_.values))
        .toVector
        .groupMapReduce(_._1)(_._2)(_ + _)
        .filter(_._2 >= agentSignificanceThreshold)
        .keySet

    val legend = Sync {
      val legendAgents = agentColorOrder.filter(significantAgents.contains)
      val legendPath = GlobalPaths.outputPath.resolve("agent-share").resolve("agent-share-weekly-legend.svg")
      val entryCount = legendAgents.size + 1
      writeSvgAndConvertToPdf(
        legendPath,
        renderSharedLegendSvg(
          legendAgents,
          agentColors,
          Vector(LineSeries("total commits", "#343a40", "6 4", "#343a40", Vector(1))),
          columns = entryCount,
          fontSize = 36,
          entryHeight = 42.0,
          padding = 2.0,
          hatchLabel = Some("no data"),
          splitRows = true
        )
      )
      println(s"Wrote agent-share legend to $legendPath")
    }

    val plots = handles.map { handle =>
      Sync {
        val data = agentSeriesForDeveloper(handle)
        if data.points.exists(_.values.nonEmpty) then
          val points = data.points.map { pt =>
            pt.copy(values = pt.values.filter((k, _) => significantAgents.contains(k)))
          }
          val svgPath = GlobalPaths.outputPath.resolve("agent-share").resolve(s"agent-share-weekly-$handle.svg")
          writeSvgAndConvertToPdf(
            svgPath,
            renderPercentageStackedWithCountLineSvg(
              "",
              points,
              agentColorOrder,
              agentColors,
              data.totalCommits,
              yRightLabel = "Commits",
              xAxisLabel = "Calendar week",
              showLegend = false,
              leadingGapPoints = leadingGapWeeks(data),
              width = 640,
              height = 590,
              bottomMargin = 175,
              labelFontSize = 34,
              axisFontSize = 30,
              axisTitleFontSize = 32
            )
          )
          println(s"Wrote agent-share weekly SVG for @$handle to $svgPath")
      }
    }

    legend +: plots
  }

  @main def makeAgentShareWeeklyPlotSvgs(): Unit = {
    agentShareWeeklyPlotSyncs().foreach(_.run(using ()))
  }

  @main def makeCommitTypesByAgentSvg(): Unit = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("commit-types"))

    val agentTypeCounts: Map[String, Map[CommitType, Int]] = DataAnalysis.taskTypeCounts
      .groupMapReduce((k, _) => k.agent)((_, v) => v) { (a, b) =>
        CommitType.values.map { ct =>
          ct -> (a.getOrElse(ct, 0) + b.getOrElse(ct, 0))
        }.toMap
      }

    val points: Vector[StackedBarPoint] = agentColorOrder.flatMap { agent =>
      val typeCounts = agentTypeCounts.getOrElse(agent, Map.empty)
      if typeCounts.values.sum > 0 then
        Some(StackedBarPoint(agent, typeCounts.map((ct, c) => ct.toString.toLowerCase -> c)))
      else None
    }.toVector

    if points.nonEmpty then
      val countPerAgent = points.map(_.values.values.sum)

      val svgPath = GlobalPaths.outputPath.resolve("commit-types").resolve("commit-types-by-agent.svg")
      writeSvgAndConvertToPdf(
        svgPath,
        renderStackedTimeSeriesSvg(
          "Commit Types by Agent",
          points,
          commitTypeOrder,
          commitTypeColors,
          "Top type",
          Vector.empty,
          xAxisLabel = "Agent"
        )
      )
      println(s"Wrote commit-types-by-agent SVG to $svgPath")

      val svgPathPct = GlobalPaths.outputPath.resolve("commit-types").resolve("commit-types-by-agent-percentage.svg")
      writeSvgAndConvertToPdf(
        svgPathPct,
        renderPercentageStackedWithCountLineSvg(
          "Commit Type Distribution by Agent",
          points,
          commitTypeOrder,
          commitTypeColors,
          countPerAgent,
          yRightLabel = "Total commits",
          xAxisLabel = "Agent"
        )
      )
      println(s"Wrote commit-types-by-agent-percentage SVG to $svgPathPct")

  }

  @main def makeCommitTypesByAgentSvgLog(): Unit = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("commit-types"))

    val agentTypeCounts: Map[String, Map[CommitType, Int]] = DataAnalysis.taskTypeCounts
      .groupMapReduce((k, _) => k.agent)((_, v) => v) { (a, b) =>
        CommitType.values.map { ct =>
          ct -> (a.getOrElse(ct, 0) + b.getOrElse(ct, 0))
        }.toMap
      }

    val points: Vector[StackedBarPoint] = agentColorOrder.flatMap { agent =>
      val typeCounts = agentTypeCounts.getOrElse(agent, Map.empty)
      if typeCounts.values.sum > 0 then
        Some(StackedBarPoint(agent, typeCounts.map((ct, c) => ct.toString.toLowerCase -> c)))
      else None
    }.toVector

    if points.nonEmpty then
      val countPerAgent = points.map(_.values.values.sum)

      val svgPathPctLog = GlobalPaths.outputPath.resolve("commit-types").resolve("commit-types-by-agent-percentage-log.svg")
      writeSvgAndConvertToPdf(
        svgPathPctLog,
        renderPercentageStackedWithCountLineSvgLog(
          "",
          points,
          commitTypeOrder,
          commitTypeColors,
          countPerAgent,
          yRightLabel = "Total commits",
          xAxisLabel = "Agent"
        )
      )
      println(s"Wrote commit-types-by-agent-percentage-log SVG to $svgPathPctLog")
  }

  private def commitTypesByAgentPerDeveloperSyncs(): Seq[Sync[Any, Unit]] = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("commit-types").resolve("per-developer"))

    val developers = DataAnalysis.taskTypeCounts.keys.map(_.developer).toVector.distinct.sorted

    developers.map { developer =>
      Sync {
        val devAgentCounts = DataAnalysis.taskTypeCounts.collect {
          case (k, v) if k.developer == developer => k.agent -> v
        }

        val points: Vector[StackedBarPoint] = agentColorOrder.flatMap { agent =>
          val typeCounts = devAgentCounts.getOrElse(agent, Map.empty)
          if typeCounts.values.sum > 0 then
            Some(StackedBarPoint(agent, typeCounts.map((ct, c) => ct.toString.toLowerCase -> c)))
          else None
        }.toVector

        if points.nonEmpty then
          val countPerAgent = points.map(_.values.values.sum)

          val svgPath = GlobalPaths.outputPath.resolve("commit-types").resolve("per-developer").resolve(s"$developer.svg")
          writeSvgAndConvertToPdf(
            svgPath,
            renderStackedTimeSeriesSvg(
              s"Commit Types by Agent \u2014 $developer",
              points,
              commitTypeOrder,
              commitTypeColors,
              "Top type",
              Vector.empty,
              xAxisLabel = "Agent"
            )
          )
          println(s"Wrote commit-types-by-agent SVG for $developer to $svgPath")

          val svgPathPct = GlobalPaths.outputPath.resolve("commit-types").resolve("per-developer").resolve(s"$developer-percentage.svg")
          writeSvgAndConvertToPdf(
            svgPathPct,
            renderPercentageStackedWithCountLineSvg(
              s"Commit Type Distribution by Agent \u2014 $developer",
              points,
              commitTypeOrder,
              commitTypeColors,
              countPerAgent,
              yRightLabel = "Total commits",
              xAxisLabel = "Agent"
            )
          )
          println(s"Wrote commit-types-by-agent-percentage SVG for $developer to $svgPathPct")
      }
    }
  }

  @main def makeCommitTypesByAgentPerDeveloperSvgs(): Unit = {
    commitTypesByAgentPerDeveloperSyncs().foreach(_.run(using ()))
  }

  /** Harness columns of the colored-table grid. Together they cover 99.9% of
    * the cohort's commits; the remaining harnesses are too rare to show. */
  private val coloredTableHarnesses: Vector[String] =
    Vector("no signal", "claude_code", "multi agent", "codex", "copilot", "amp")

  private def coloredTablePanel(developer: String): Option[ColoredTablePanel] = {
    import com.github.tototoshi.csv.*

    val csvPath = GlobalPaths.outputPath.resolve("agents-by-commit-type").resolve("per-developer").resolve(s"$developer-percentage.csv")
    if !Files.exists(csvPath) then
      println(s"Missing $csvPath, skipping $developer")
      None
    else
      val reader = CSVReader.open(csvPath.toFile)
      val rows   = try reader.allWithHeaders() finally reader.close()

      def share(row: Map[String, String], harness: String): Double =
        row.get(harness).flatMap(_.toDoubleOption).getOrElse(0.0)

      val byType   = rows.map(row => row("commit_type") -> row).toMap
      val dataRows = commitTypeOrder.map(t => byType.getOrElse(t, Map.empty[String, String]))
      val totalRow = byType.getOrElse("total", Map.empty[String, String])

      // Baseline per harness is its share of all the developer's commits; the
      // spread is measured as the deviation of each commit type from it.
      val columnStats = coloredTableHarnesses.map { harness =>
        val baseline = share(totalRow, harness)
        val values   = dataRows.map(share(_, harness))
        (baseline, math.sqrt(values.map(v => math.pow(v - baseline, 2)).sum / values.size))
      }
      val values = (dataRows :+ totalRow).map(row => coloredTableHarnesses.map(share(row, _)))
      Some(ColoredTablePanel(developer, values, columnStats))
  }

  @main def makeWeeklyPlotSvgs(): Unit = {
    weeklyPlotSyncs().foreach(_.run(using ()))
  }

  @main def makeAgentsByCommitTypeColoredTables(): Unit = {
    val outDir = GlobalPaths.outputPath.resolve("agents-by-commit-type").resolve("task-harness-coupling")
    Files.createDirectories(outDir)

    val panels = trackedHandles.toVector.sortBy(_.toLowerCase).flatMap(coloredTablePanel)
    val gridPath = outDir.resolve("task-harness-coupling-by-developer.svg")
    writeSvg(gridPath, renderColoredTableGrid(panels, coloredTableHarnesses, commitTypeOrder :+ "All commits"))
    println(s"Wrote task-harness coupling grid to $gridPath")
  }

  @main def makeHarnessWeightedFrequencySvg(): Unit = {
    Files.createDirectories(GlobalPaths.outputPath.resolve("harness-frequency"))

    val frequencies = DataAnalysis.harnessWeightedFrequencies

    // One bar per agent, value = mean developer share (%). Shares span three orders
    // of magnitude, so values are kept in hundredths of a percent and drawn on a
    // logarithmic axis; rounding to whole percents would flatten every harness
    // below one percent to the same bar height.
    val points: Vector[StackedBarPoint] =
      activeStackKeys(
        frequencies.map(f => StackedBarPoint(f.agent, Map(f.agent -> math.round(f.meanDeveloperSharePct * 100).toInt))),
        agentColorOrder
      ).flatMap { agent =>
        frequencies.find(_.agent == agent).map { f =>
          StackedBarPoint(agent, Map(agent -> math.max(1, math.round(f.meanDeveloperSharePct * 100).toInt)))
        }
      }.toVector

    if points.nonEmpty then
      val svgPath = GlobalPaths.outputPath.resolve("harness-frequency").resolve("harness-weighted-frequency.svg")
      // Harness names are long enough that a vertical layout has to rotate them and
      // still runs out of width, so the bars are drawn horizontally and the labels
      // get their own unrotated row each.
      writeSvgAndConvertToPdf(
        svgPath,
        renderHorizontalStackedTimeSeriesSvg(
          title = "",
          points = points,
          stackOrder = agentColorOrder,
          colors = agentColors,
          yAxisLabel = "Agent Harness",
          xAxisLabel = "Mean developer share (%)",
          showLegend = false,
          leftMargin = 190.0,
          bottomMargin = 80.0,
          rowHeight = 30.0,
          logScale = true,
          valueScale = 0.01,
          logMinExponent = Some(-1)
        )
      )
      println(s"Wrote harness-weighted-frequency SVG to $svgPath")
  }

  @main def makeAllRq2Svgs(): Unit = {
    val allSyncs = Vector(
      weeklyPlotSyncs(),
      // makeRq2CommitTypeSvgs(),
      commitTypePerAgentSyncs(),
      // makeRq2LinesChangedBoxplots(),
      // makeRq2LinesChangedWeeklyStackedSvgs(),
    ).flatten

    allSyncs.strucMap(_.run(using ()))
    ()

  }
}
