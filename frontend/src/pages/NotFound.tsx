import { Result } from "antd";
import { Link } from "react-router-dom";

export default function NotFound() {
  return (
    <Result
      status="404"
      title="页面不存在"
      subTitle="该地址不属于任何一端的已交付路由。"
      extra={<Link to="/">回到入口</Link>}
    />
  );
}
