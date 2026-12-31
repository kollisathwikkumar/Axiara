import React, { useEffect, useState } from "react";
import { AbsoluteFill, Audio, Sequence, continueRender, delayRender, staticFile } from "remotion";
import { ensureFontsLoaded } from "./fonts";
import { SCENES } from "./theme";
import { Scene01PixelMark } from "./scenes/Scene01PixelMark";
import { Scene02GradientReveal } from "./scenes/Scene02GradientReveal";
import { Scene03MosaicPullback } from "./scenes/Scene03MosaicPullback";
import { Scene04SplitColumns } from "./scenes/Scene04SplitColumns";
import { Scene05BadgeToApp } from "./scenes/Scene05BadgeToApp";
import { Scene06DrawerZoom } from "./scenes/Scene06DrawerZoom";
import { Scene07AttachCards } from "./scenes/Scene07AttachCards";
import { Scene08ClickAndPullback } from "./scenes/Scene08ClickAndPullback";
import { Scene09RefineAndSend } from "./scenes/Scene09RefineAndSend";
import { Scene10ProgressDisclosure } from "./scenes/Scene10ProgressDisclosure";
import { Scene11TextInterlude } from "./scenes/Scene11TextInterlude";
import { Scene12SplitVerifyExport } from "./scenes/Scene12SplitVerifyExport";
import { Scene13ConfirmAndReturn } from "./scenes/Scene13ConfirmAndReturn";

export const AxiaraLaunch: React.FC<{ withAudio?: boolean }> = ({
  withAudio = true,
}) => {
  const [handle] = useState(() => delayRender("Loading Axiara fonts"));

  useEffect(() => {
    ensureFontsLoaded()
      .then(() => continueRender(handle))
      .catch(() => continueRender(handle));
  }, [handle]);

  return (
    <AbsoluteFill>
      {withAudio && <Audio src={staticFile("axiara-score.wav")} volume={0.92} />}

      <Sequence from={SCENES.s01.start} durationInFrames={SCENES.s01.dur} premountFor={15}>
        <Scene01PixelMark />
      </Sequence>
      <Sequence from={SCENES.s02.start} durationInFrames={SCENES.s02.dur} premountFor={15}>
        <Scene02GradientReveal />
      </Sequence>
      <Sequence from={SCENES.s03.start} durationInFrames={SCENES.s03.dur} premountFor={15}>
        <Scene03MosaicPullback />
      </Sequence>
      <Sequence from={SCENES.s04.start} durationInFrames={SCENES.s04.dur} premountFor={15}>
        <Scene04SplitColumns />
      </Sequence>
      <Sequence from={SCENES.s05.start} durationInFrames={SCENES.s05.dur} premountFor={15}>
        <Scene05BadgeToApp />
      </Sequence>
      <Sequence from={SCENES.s06.start} durationInFrames={SCENES.s06.dur} premountFor={15}>
        <Scene06DrawerZoom />
      </Sequence>
      <Sequence from={SCENES.s07.start} durationInFrames={SCENES.s07.dur} premountFor={15}>
        <Scene07AttachCards />
      </Sequence>
      <Sequence from={SCENES.s08.start} durationInFrames={SCENES.s08.dur} premountFor={15}>
        <Scene08ClickAndPullback />
      </Sequence>
      <Sequence from={SCENES.s09.start} durationInFrames={SCENES.s09.dur} premountFor={15}>
        <Scene09RefineAndSend />
      </Sequence>
      <Sequence from={SCENES.s10.start} durationInFrames={SCENES.s10.dur} premountFor={15}>
        <Scene10ProgressDisclosure />
      </Sequence>
      <Sequence from={SCENES.s11.start} durationInFrames={SCENES.s11.dur} premountFor={15}>
        <Scene11TextInterlude />
      </Sequence>
      <Sequence from={SCENES.s12.start} durationInFrames={SCENES.s12.dur} premountFor={15}>
        <Scene12SplitVerifyExport />
      </Sequence>
      <Sequence from={SCENES.s13.start} durationInFrames={SCENES.s13.dur} premountFor={15}>
        <Scene13ConfirmAndReturn />
      </Sequence>
    </AbsoluteFill>
  );
};
