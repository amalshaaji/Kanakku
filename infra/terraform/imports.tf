# Plan these imports while CloudFormation still owns the resources.
# Apply only after the retained-resource ownership transfer is verified.
import {
  to = aws_lightsail_instance.host
  id = "kanakkupro"
}
import {
  to = aws_lightsail_static_ip.public
  id = "kanakkupro-ip"
}
import {
  to = aws_lightsail_static_ip_attachment.host
  id = "kanakkupro-ip"
}
