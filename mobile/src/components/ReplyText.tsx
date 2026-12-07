import { memo, useMemo } from "react";
import { Alert, Linking, StyleSheet, Text, type StyleProp, type TextStyle } from "react-native";
import { COLORS } from "../constants/theme";
import type { AppLanguage } from "../utils/appLanguage";
import { splitReplyLinks } from "../utils/replyLinks";
import { translate } from "../utils/uiLanguage";

type Props = {
  content: string;
  baseUrl: string;
  language: AppLanguage;
  style: StyleProp<TextStyle>;
  complete?: boolean;
};

export const ReplyText = memo(function ReplyText({ content, baseUrl, language, style, complete = true }: Props) {
  const segments = useMemo(() => complete ? splitReplyLinks(content, baseUrl) : [], [content, baseUrl, complete]);
  if (!segments.some(segment => segment.url)) return <Text selectable style={style}>{content}</Text>;

  return (
    <Text style={style}>
      {segments.map(({ text, url }, index) => url ? (
        <Text
          key={index}
          accessibilityRole="link"
          accessibilityHint={url}
          style={styles.link}
          onPress={() => {
            void Linking.openURL(url).catch(() => Alert.alert(translate(language, "Не удалось открыть ссылку")));
          }}
        >
          {text}
        </Text>
      ) : text)}
    </Text>
  );
});

const styles = StyleSheet.create({
  link: { color: COLORS.sky, textDecorationLine: "underline" },
});
